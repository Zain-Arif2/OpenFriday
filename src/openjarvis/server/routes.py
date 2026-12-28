"""Route handlers for the OpenAI-compatible API server."""

from __future__ import annotations

import asyncio
import logging
import threading
import uuid
import weakref
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from openjarvis.core.paths import get_config_dir
from openjarvis.core.types import Message, Role, ToolCall
from openjarvis.server.model_capabilities import is_embed_only_model
from openjarvis.server.models import (
    ChatCompletionChunk,
    ChatCompletionRequest,
    ChatCompletionResponse,
    Choice,
    ChoiceMessage,
    ComplexityInfo,
    DeltaMessage,
    ModelListResponse,
    ModelObject,
    StreamChoice,
    UsageInfo,
)

router = APIRouter()


def _to_messages(chat_messages) -> list[Message]:
    """Convert Pydantic ChatMessage objects to core Message objects."""
    messages = []
    for m in chat_messages:
        role = Role(m.role) if m.role in {r.value for r in Role} else Role.USER
        messages.append(
            Message(
                role=role,
                content=m.content or "",
                name=m.name,
                tool_calls=[
                    ToolCall(
                        id=tool_call.get("id", ""),
                        name=tool_call.get("function", {}).get("name", ""),
                        arguments=tool_call.get("function", {}).get("arguments", "{}"),
                    )
                    for tool_call in (m.tool_calls or [])
                ]
                or None,
                tool_call_id=m.tool_call_id,
            )
        )
    return messages


def _friday_identity_prompt(model: str) -> str:
    """Build a short identity line that describes the selected model honestly."""
    from openjarvis.server.cloud_router import is_cloud_model

    if is_cloud_model(model):
        return "You are Friday, the assistant of OpenFriday. Be concise and accurate."
    return (
        "You are Friday, the assistant of OpenFriday. You run locally. "
        "Be concise and accurate."
    )


def _ensure_identity_prompt(
    messages: list[Message],
    app_config,
    *,
    model: str = "",
    compact: bool = False,
) -> list[Message]:
    """Return one leading system message, adding identity when needed.

    The desktop UI's chat backend posts only user/assistant turns to
    ``/v1/chat/completions`` (see ``frontend/.../Chat/InputArea.tsx``), so
    nothing grounds the model's identity. Without a system prompt the model
    answers from its training identity (e.g. "I'm Claude", "I am Qwen"),
    which is what #540 reported. The CLI paths inject this via
    ``SystemPromptBuilder`` / ``BaseAgent``; the engine-direct server paths
    did not. This mirrors the agent fallback in ``agents/_stubs.py``.

    If any caller-supplied message already carries a system role, the caller
    has supplied their own grounding and we do not add the server identity.
    All system messages are still folded into one leading entry because some
    chat templates reject multiple or mid-history system roles. Internally
    tagged memory context does not count as caller grounding.

    Resolution of the identity text: the config comes from ``app.state`` when
    wired, otherwise ``load_config()``; the prompt itself is assembled by
    ``SystemPromptBuilder`` from ``agent.default_system_prompt`` plus the
    persona files (SOUL.md/MEMORY.md/USER.md), matching
    ``_build_managed_system_prompt`` in ``agent_manager_routes.py``. Config
    resolution is wrapped so a broken/missing config degrades to "no
    injection" rather than crashing the endpoint, but the failure is logged
    (per REVIEW.md — never silently swallow).
    """

    def _is_caller_system_prompt(m: Message) -> bool:
        return m.role == Role.SYSTEM and not m.metadata.get("memory_context")

    system_messages = [message for message in messages if message.role == Role.SYSTEM]
    caller_supplied_system = any(
        _is_caller_system_prompt(message) for message in system_messages
    )
    identity_already_applied = any(
        message.metadata.get("openjarvis_identity_prompt")
        for message in system_messages
    )

    has_friday_identity = any(
        "You are Friday, the assistant of OpenFriday" in message.text
        for message in system_messages
    )
    prompt = (
        _friday_identity_prompt(model)
        if compact and model and not caller_supplied_system and not has_friday_identity
        else ""
    )
    if (
        not compact
        and not prompt
        and not caller_supplied_system
        and not identity_already_applied
    ):
        try:
            cfg = app_config
            if cfg is None:
                from openjarvis.core.config import load_config

                cfg = load_config()

            from openjarvis.prompt.builder import SystemPromptBuilder

            builder = SystemPromptBuilder(
                agent_template=cfg.agent.default_system_prompt or "",
                memory_files_config=getattr(cfg, "memory_files", None),
                system_prompt_config=getattr(cfg, "system_prompt", None),
            )
            prompt = builder.build()
        except Exception:
            logging.getLogger("openjarvis.server").debug(
                "Identity system prompt resolution failed; "
                "serving request without identity grounding",
                exc_info=True,
            )

    system_parts = []
    if prompt:
        system_parts.append(prompt)
    system_parts.extend(message.text for message in system_messages if message.text)
    non_system_messages = [
        message for message in messages if message.role != Role.SYSTEM
    ]

    if not system_parts:
        return non_system_messages

    if system_messages:
        first_system = system_messages[0]
        metadata = dict(first_system.metadata)
        if prompt:
            # Preserve the first system message's metadata while tagging the
            # server-built identity so BaseAgent does not build it a second
            # time if this normalized conversation later reaches agent code.
            metadata["openjarvis_identity_prompt"] = True
        combined_system = replace(
            first_system,
            content="\n\n".join(system_parts),
            metadata=metadata,
        )
    else:
        combined_system = Message(
            role=Role.SYSTEM,
            content=prompt,
            metadata={"openjarvis_identity_prompt": True},
        )

    return [combined_system, *non_system_messages]


def _should_use_server_agent(request_body: ChatCompletionRequest, agent) -> bool:
    """Keep agent/tool loops opt-in for streaming GUI chat."""
    if agent is None or request_body.tools:
        return False
    if not request_body.stream:
        return True
    return request_body.use_agent


@router.post("/v1/chat/completions")
async def chat_completions(request_body: ChatCompletionRequest, request: Request):
    """Handle chat completion requests (streaming and non-streaming)."""
    engine = request.app.state.engine
    agent = getattr(request.app.state, "agent", None)
    model = request_body.model
    use_server_agent = _should_use_server_agent(request_body, agent)

    # Inject memory context into messages before dispatching
    config = getattr(request.app.state, "config", None)
    memory_backend = getattr(request.app.state, "memory_backend", None)
    if (
        config is not None
        and config.agent.context_from_memory
        and request_body.messages
        and (not request_body.stream or use_server_agent)
    ):
        try:
            from openjarvis.tools.storage.context import ContextConfig, inject_context

            memory_service = getattr(request.app.state, "memory_service", None)
            facts = memory_service.list_facts() if memory_service is not None else []

            # Extract query from the last user message
            query_text = ""
            for m in reversed(request_body.messages):
                if m.role == "user" and m.content:
                    query_text = m.content
                    break

            if query_text:
                messages = _to_messages(request_body.messages)
                # Direct engine paths need the server identity folded into
                # memory here so adapters receive one leading system message.
                # Agent paths build that same identity in BaseAgent; injecting
                # it at both layers duplicates the prompt around memory.
                if not use_server_agent:
                    messages = _ensure_identity_prompt(
                        messages, config, model=model, compact=True
                    )
                ctx_cfg = ContextConfig(
                    top_k=config.memory.context_top_k,
                    min_score=config.memory.context_min_score,
                    max_context_tokens=config.memory.context_max_tokens,
                )
                enriched = inject_context(
                    query_text,
                    messages,
                    memory_backend,
                    config=ctx_cfg,
                    facts=facts,
                )
                # Rebuild after identity/context merging so downstream engine
                # adapters always receive exactly one system message.
                from openjarvis.server.models import ChatMessage

                new_msgs = []
                for msg in enriched:
                    new_msgs.append(
                        ChatMessage(
                            role=msg.role.value,
                            content=msg.content,
                            name=msg.name,
                            tool_calls=[
                                {
                                    "id": tool_call.id,
                                    "type": "function",
                                    "function": {
                                        "name": tool_call.name,
                                        "arguments": tool_call.arguments,
                                    },
                                }
                                for tool_call in (msg.tool_calls or [])
                            ]
                            or None,
                            tool_call_id=getattr(msg, "tool_call_id", None),
                        )
                    )
                request_body.messages = new_msgs
        except Exception:
            logging.getLogger("openjarvis.server").debug(
                "Memory context injection failed",
                exc_info=True,
            )

    # Run complexity analysis on the last user message
    complexity_info = None
    query_text_for_complexity = ""
    for m in reversed(request_body.messages):
        if m.role == "user" and m.content:
            query_text_for_complexity = m.content
            break
    if query_text_for_complexity:
        try:
            from openjarvis.learning.routing.complexity import (
                adjust_tokens_for_model,
                score_complexity,
            )

            cr = score_complexity(query_text_for_complexity)
            suggested = adjust_tokens_for_model(
                cr.suggested_max_tokens,
                model,
            )
            complexity_info = ComplexityInfo(
                score=cr.score,
                tier=cr.tier,
                suggested_max_tokens=suggested,
            )
            # Bump max_tokens when complexity suggests more than what
            # the client requested — never reduce below the request value.
            if suggested > request_body.max_tokens:
                request_body.max_tokens = suggested
        except Exception:
            logging.getLogger("openjarvis.server").debug(
                "Complexity analysis failed",
                exc_info=True,
            )

    if request_body.stream:
        # When the client passes `tools`, stream the model's raw
        # OpenAI-compat function-calling decision directly from the engine
        # (bypassing the agent) — the streaming mirror of the non-streaming
        # #454 fix. Routing client-supplied tools through a server-side agent
        # would execute the agent's different tool set and drop the raw tool
        # call the caller expects (#414).
        #
        # Plain streaming chat goes directly to the selected engine for
        # incremental output. The GUI opts into the configured server agent
        # with `use_agent`; client-supplied tools keep their raw tool-call path.
        if request_body.tools:
            return await _handle_stream_tools(
                engine,
                model,
                request_body,
                complexity_info,
                app_config=config,
                bus=getattr(request.app.state, "bus", None),
                memory_service=getattr(request.app.state, "memory_service", None),
            )
        if use_server_agent:
            return await _handle_agent_stream(
                agent,
                model,
                request_body,
                complexity_info,
                trace_store=getattr(request.app.state, "trace_store", None),
                bus=getattr(request.app.state, "bus", None),
                memory_service=getattr(request.app.state, "memory_service", None),
            )
        return await _handle_stream(
            engine,
            model,
            request_body,
            complexity_info,
            trace_store=getattr(request.app.state, "trace_store", None),
            app_config=config,
            bus=getattr(request.app.state, "bus", None),
            memory_service=getattr(request.app.state, "memory_service", None),
        )

    # Non-streaming: use agent if available, otherwise direct engine call.
    #
    # EXCEPTION: when the client explicitly passed `tools`, they're asking
    # for raw OpenAI-compat function-calling — return the model's
    # tool_call decision verbatim. Routing through `_handle_agent` would
    # call `agent.run(input_text)`, which IGNORES `request_body.tools`,
    # runs the agent's own internal tool loop with its own (different)
    # tool spec, and returns only `result.content` — so the model's
    # tool_calls vanish and the user sees a generic acknowledgement
    # (e.g. "Understood. If you have another request...") that the
    # agent's re-prompted LLM produced. See #414.
    #
    # If a future caller needs agent orchestration WITH client-supplied
    # tools (e.g. injecting MCP tools through this endpoint and wanting
    # the agent to execute them), add an explicit opt-in header rather
    # than removing this guard — silent re-routing is what produced #414.
    # ``_handle_agent`` (sync ``agent.run()``) and ``_handle_direct`` (sync
    # ``engine.generate()``) both make blocking upstream calls; run them in a
    # worker thread so a slow/wedged non-streaming request can't stall the
    # event loop and every other concurrent request with it.
    if use_server_agent:
        response = await asyncio.to_thread(
            _handle_agent,
            agent,
            model,
            request_body,
            complexity_info,
            trace_store=getattr(request.app.state, "trace_store", None),
            bus=getattr(request.app.state, "bus", None),
        )
    else:
        bus = getattr(request.app.state, "bus", None)
        response = await asyncio.to_thread(
            _handle_direct,
            engine,
            model,
            request_body,
            bus=bus,
            complexity_info=complexity_info,
            app_config=config,
        )

    # Hand the completed exchange to the background memory service.
    _remember_exchange(
        getattr(request.app.state, "memory_service", None),
        query_text_for_complexity,
        response,
        bus=getattr(request.app.state, "bus", None),
        source="server.chat",
    )
    return response


def _response_content(response) -> str:
    """Extract assistant text from an OpenAI-compatible response object."""
    content = ""
    choices = getattr(response, "choices", None)
    if choices:
        content = getattr(choices[0].message, "content", "") or ""
    return content


def _record_completed_exchange(
    memory_service,
    user_text: str,
    assistant_text: str,
    *,
    bus=None,
    source: str = "server.chat",
) -> None:
    """Publish or submit a completed exchange without blocking a reply."""
    if not user_text:
        return
    try:
        if bus is not None:
            from openjarvis.memory import publish_completed_exchange

            publish_completed_exchange(
                bus,
                user_text,
                assistant_text,
                source=source,
            )
        elif memory_service is not None:
            memory_service.submit(user_text, assistant_text)
    except Exception:  # noqa: BLE001 — memory is best-effort, never fail a reply
        logging.getLogger("openjarvis.server").debug(
            "Memory submit failed",
            exc_info=True,
        )


def _remember_exchange(
    memory_service,
    user_text: str,
    response,
    *,
    bus=None,
    source: str = "server.chat",
) -> None:
    """Record a completed non-streaming exchange."""
    _record_completed_exchange(
        memory_service,
        user_text,
        _response_content(response),
        bus=bus,
        source=source,
    )


def _ollama_model_host(engine: Any, *, model_name: str | None = None) -> str | None:
    """Resolve the configured Ollama host, respecting known ownership on delete."""
    from openjarvis.engine.multi import MultiEngine
    from openjarvis.security.guardrails import GuardrailsEngine
    from openjarvis.telemetry.instrumented_engine import InstrumentedEngine

    visited: set[int] = set()

    def _walk(current: Any) -> Iterator[str]:
        if current is None or id(current) in visited:
            return
        visited.add(id(current))

        if isinstance(current, InstrumentedEngine):
            yield from _walk(current._inner)
        elif isinstance(current, GuardrailsEngine):
            yield from _walk(current._engine)
        elif isinstance(current, MultiEngine):
            if model_name is not None:
                # Use the same ownership as inference without refreshing
                # other engines on the async model-management route.
                owner = current._model_map.get(model_name)
                if owner is not None:
                    yield from _walk(owner)
                    return
            for _, sub_engine in current._engines:
                yield from _walk(sub_engine)
        elif getattr(current, "engine_id", "") == "ollama":
            host = getattr(current, "_host", None)
            if isinstance(host, str) and host.strip():
                yield host

    hosts = _walk(engine)
    host = next(hosts, None)
    # Pulls still use the first configured Ollama. A delete without a
    # cached owner must never guess between distinct Ollama hosts.
    if model_name is not None and any(other != host for other in hosts):
        return None
    return host


def _engine_key_for_model(engine: Any, model: str) -> str | None:
    """Resolve the engine that advertised *model* through wrapper layers."""
    from openjarvis.engine.multi import MultiEngine
    from openjarvis.security.guardrails import GuardrailsEngine
    from openjarvis.telemetry.instrumented_engine import InstrumentedEngine

    current = engine
    while current is not None:
        if isinstance(current, MultiEngine):
            return current.engine_key_for(model)
        if isinstance(current, InstrumentedEngine):
            current = current._inner
            continue
        if isinstance(current, GuardrailsEngine):
            current = current._engine
            continue
        engine_id = getattr(current, "engine_id", None)
        return engine_id if isinstance(engine_id, str) else None
    return None


def _local_engine_advertises(
    engine: Any, model: str, *, known_models: set[str] | None = None
) -> bool:
    """Whether a non-cloud engine behind *engine* lists *model* verbatim.

    Local OpenAI-compatible servers such as LM Studio advertise
    ``publisher/model`` IDs (e.g. ``qwen/qwen3-4b-2507``) that look like
    OpenRouter IDs to :func:`~openjarvis.server.cloud_router.is_cloud_model`.
    When a local engine lists the exact ID, it owns the model.
    """
    from openjarvis.engine.multi import MultiEngine
    from openjarvis.security.guardrails import GuardrailsEngine
    from openjarvis.telemetry.instrumented_engine import InstrumentedEngine

    current = engine
    mapped_owner = False
    while True:
        if isinstance(current, InstrumentedEngine):
            current = current._inner
        elif isinstance(current, GuardrailsEngine):
            current = current._engine
        elif isinstance(current, MultiEngine):
            key = current.engine_key_for(model)
            current = next((eng for k, eng in current._engines if k == key), None)
            if current is None:
                return False
            mapped_owner = True
        else:
            break
    if getattr(current, "is_cloud", False) is True:
        return False
    if mapped_owner:
        return True
    if known_models is not None:
        return model in known_models
    try:
        return model in current.list_models()
    except Exception:
        logging.getLogger("openjarvis.server").debug(
            "Local model discovery failed; keeping ambiguous provider IDs local"
        )
        return "/" in model


def _uses_direct_cloud_router(engine: Any, model: str) -> bool:
    """Whether *model* should bypass the configured engine for direct cloud."""
    from openjarvis.server.cloud_router import get_provider, is_cloud_model

    if not is_cloud_model(model):
        return False
    engine_key = _engine_key_for_model(engine, model)
    if engine_key == "litellm":
        return False
    if engine_key == "nim":
        # Bare org/model IDs belong to the configured NIM backend. Explicit
        # cloud-provider namespaces and native cloud IDs retain their route.
        # Do not make a blocking model-list HTTP request on every chat turn.
        provider = get_provider(model)
        return "/" not in model or model.startswith(f"{provider}/")
    provider = get_provider(model)
    if model.startswith(f"{provider}/"):
        return True
    return not _local_engine_advertises(engine, model)


def _handle_direct(
    engine,
    model: str,
    req: ChatCompletionRequest,
    bus=None,
    complexity_info=None,
    app_config=None,
) -> ChatCompletionResponse:
    """Direct engine call without agent."""
    messages = _to_messages(req.messages)
    messages = _ensure_identity_prompt(messages, app_config)
    kwargs: dict[str, Any] = {}
    if req.tools:
        kwargs["tools"] = req.tools
    if bus:
        from openjarvis.telemetry.instrumented_engine import InstrumentedEngine
        from openjarvis.telemetry.wrapper import instrumented_generate

        # `app.state.engine` may already be an InstrumentedEngine (the
        # common case when telemetry is wired in). If we then wrap it
        # with `instrumented_generate`, BOTH layers fire a
        # TELEMETRY_RECORD per call:
        #
        #   - InstrumentedEngine.generate() publishes a FULL record
        #     (energy_joules, GPU stats, token_counting_version, ...).
        #   - instrumented_generate() publishes a BARE record (timing +
        #     tokens only; no energy meter, no version stamp).
        #
        # The doubled count was the dominant driver of the bimodal
        # Wh/token distribution on the public leaderboard.
        #
        # The fix below is NOT "unwrap and call instrumented_generate":
        # that would have replaced "doubled records" with "every
        # request emits only a bare record with no energy / no version",
        # which the leaderboard's `current_methodology_only=True` filter
        # would then drop entirely. Instead, when the engine is already
        # an InstrumentedEngine, skip the wrapper and call `generate`
        # directly — InstrumentedEngine publishes the full per-record
        # event itself with energy + version intact. Only fall back to
        # the lightweight wrapper for engines that aren't already
        # instrumented.
        if isinstance(engine, InstrumentedEngine):
            result = engine.generate(
                messages,
                model=model,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                **kwargs,
            )
        else:
            result = instrumented_generate(
                engine,
                messages,
                model=model,
                bus=bus,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                **kwargs,
            )
    else:
        result = engine.generate(
            messages,
            model=model,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
            **kwargs,
        )
    content = result.get("content", "")
    usage = result.get("usage", {})

    choice_msg = ChoiceMessage(role="assistant", content=content)
    # Include tool calls if present
    tool_calls = result.get("tool_calls")
    if tool_calls:
        choice_msg.tool_calls = [
            {
                "id": tc.get("id", ""),
                "type": "function",
                "function": {
                    "name": tc.get("name", ""),
                    "arguments": tc.get("arguments", "{}"),
                },
            }
            for tc in tool_calls
        ]

    return ChatCompletionResponse(
        model=model,
        choices=[
            Choice(
                message=choice_msg,
                finish_reason=result.get("finish_reason", "stop"),
            )
        ],
        usage=UsageInfo(
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            total_tokens=usage.get("total_tokens", 0),
        ),
        complexity=complexity_info,
    )


# _handle_agent runs on a worker thread (via asyncio.to_thread) for both
# the streaming and non-streaming routes, so concurrent requests against
# the same shared agent execute on real OS threads and can genuinely
# interleave. A lock per agent *instance* serializes the
# override-run-restore critical section below so one request's temporary
# `model` override can never be read as another's "original" value (#759).
# Key by object identity rather than by the agent itself: custom agents may be
# unhashable or may not support weak references.  The values are weak so this
# registry retains neither the agent nor an idle lock.  A caller keeps the lock
# alive from lookup through the full override/run/restore critical section.
_agent_model_locks: "weakref.WeakValueDictionary[int, threading.Lock]" = (
    weakref.WeakValueDictionary()
)
_agent_model_locks_guard = threading.Lock()


def _get_agent_model_lock(agent: Any) -> threading.Lock:
    """Return the lock serializing model overrides for *agent*, creating it
    on first use. One lock per agent instance, not global, so unrelated
    agents don't serialize against each other."""
    agent_id = id(agent)
    with _agent_model_locks_guard:
        lock = _agent_model_locks.get(agent_id)
        if lock is None:
            lock = threading.Lock()
            _agent_model_locks[agent_id] = lock
        return lock


def _handle_agent(
    agent,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    trace_store=None,
    bus=None,
) -> ChatCompletionResponse:
    """Run through agent.

    When *trace_store* is set, the agent run is wrapped in a
    ``TraceCollector`` (mirroring ``system/orchestrator.py``) so every
    completion records a ``Trace`` to ``traces.db``. Previously this endpoint
    called ``agent.run()`` raw, so the server never produced traces:
    ``traces.db`` stayed empty and spec_search's cold-start gate
    (``check_readiness``, min 20 traces) could never open.
    """
    from openjarvis.agents._stubs import AgentContext

    # Build context from prior messages
    ctx = AgentContext()
    if len(req.messages) > 1:
        prior = _to_messages(req.messages[:-1])
        for m in prior:
            ctx.conversation.add(m)

    # Last message is the input
    input_text = req.messages[-1].content if req.messages else ""

    # Override agent model for this request if the caller specified one.
    # Locked for the full override-run-restore cycle (#759): only the
    # override/restore lines racing wouldn't be enough, since agent.run()
    # itself reads self._model throughout the call.
    with _get_agent_model_lock(agent):
        original_model = agent._model
        if model:
            agent._model = model
        try:
            if trace_store is not None:
                from openjarvis.traces.collector import TraceCollector

                collector = TraceCollector(agent, store=trace_store, bus=bus)
                result = collector.run(input_text, context=ctx)
            else:
                result = agent.run(input_text, context=ctx)
        finally:
            agent._model = original_model

    usage = UsageInfo(
        prompt_tokens=result.metadata.get("prompt_tokens", 0),
        completion_tokens=result.metadata.get("completion_tokens", 0),
        total_tokens=result.metadata.get("total_tokens", 0),
    )

    # Include audio metadata if the agent produced audio (e.g. morning digest)
    audio_meta = None
    audio_path = result.metadata.get("audio_path", "")
    if audio_path:
        from pathlib import Path

        from openjarvis.server.models import AudioMeta

        if Path(audio_path).exists():
            audio_meta = AudioMeta(url="/api/digest/audio")

    return ChatCompletionResponse(
        model=model,
        choices=[
            Choice(
                message=ChoiceMessage(
                    role="assistant",
                    content=result.content,
                    audio=audio_meta,
                ),
                finish_reason="stop",
            )
        ],
        usage=usage,
        complexity=complexity_info,
    )


async def _handle_agent_stream(
    agent,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    trace_store=None,
    bus=None,
    memory_service=None,
):
    """Run the configured agent and return its result as an SSE response.

    Agents own the tool-execution loop, which is synchronous today.  Run that
    loop in a worker thread and stream its final answer once complete.  This
    keeps ``stream:true`` clients (including the desktop UI) on the same agent
    and configured toolkit as non-streaming requests instead of bypassing the
    agent and silently dropping server-side tools.

    Requests that explicitly supply OpenAI ``tools`` continue to use
    ``_handle_stream_tools`` so their raw tool-call deltas are preserved.
    """
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    query_text = ""
    for message in reversed(req.messages):
        if message.role == "user" and message.content:
            query_text = message.content
            break

    async def generate():
        first_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[StreamChoice(delta=DeltaMessage(role="assistant"))],
        )
        yield f"data: {first_chunk.model_dump_json()}\n\n"

        try:
            response = await asyncio.to_thread(
                _handle_agent,
                agent,
                model,
                req,
                complexity_info,
                trace_store=trace_store,
                bus=bus,
            )
        except Exception as exc:
            logging.getLogger("openjarvis.server").error(
                "Agent stream error: %s",
                exc,
                exc_info=True,
            )
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content=f"Sorry, an error occurred: {exc}",
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return

        content = _response_content(response)
        if content:
            content_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[StreamChoice(delta=DeltaMessage(content=content))],
            )
            yield f"data: {content_chunk.model_dump_json()}\n\n"

        import json as _json

        finish_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[
                StreamChoice(delta=DeltaMessage(), finish_reason="stop"),
            ],
        )
        finish_data = _json.loads(finish_chunk.model_dump_json())
        finish_data["usage"] = response.usage.model_dump()
        if complexity_info is not None:
            finish_data["complexity"] = complexity_info.model_dump()
        # ``_handle_agent`` already decided whether THIS run produced audio.
        # Streaming used to drop that, leaving clients no way to tell a digest
        # reply from any other, so the desktop UI asked /api/digest instead --
        # a global question that says a digest exists, not that this answer is
        # one. Carry the per-response answer here, like usage and complexity.
        audio_meta = response.choices[0].message.audio if response.choices else None
        if audio_meta is not None:
            finish_data["audio"] = audio_meta.model_dump()
        yield f"data: {_json.dumps(finish_data)}\n\n"

        _record_completed_exchange(
            memory_service,
            query_text,
            content,
            bus=bus,
            source="server.chat.stream",
        )
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


async def _handle_stream_tools(
    engine,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    app_config=None,
    bus=None,
    memory_service=None,
):
    """Stream a raw OpenAI-compat function-calling response via SSE.

    Used when the client passes `tools` together with `stream:true`.  Sources
    tool_calls from ``engine.stream_full()`` (which forwards the tools to the
    backend and parses tool_calls out of the streamed response) and emits them
    as SSE deltas, bypassing the agent entirely.  This is the streaming mirror
    of the non-streaming ``_handle_direct`` tool path.

    Engines without a tool-aware ``stream_full`` override fall back to the
    base-class default (content tokens + a ``stop`` finish_reason, no
    tool_calls) — identical to the prior plain-stream behaviour, so this never
    regresses non-tool-capable engines.
    """
    messages = _to_messages(req.messages)
    messages = _ensure_identity_prompt(messages, app_config, model=model, compact=True)
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    use_cloud = await asyncio.to_thread(_uses_direct_cloud_router, engine, model)
    telemetry_engine = (
        "cloud" if use_cloud else (_engine_key_for_model(engine, model) or "ollama")
    )
    query_text = ""
    for _m in reversed(req.messages):
        if _m.role == "user" and _m.content:
            query_text = _m.content
            break

    async def generate():
        full_content = ""
        # Send the role chunk first (OpenAI convention).
        first_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[StreamChoice(delta=DeltaMessage(role="assistant"))],
        )
        yield f"data: {first_chunk.model_dump_json()}\n\n"

        finish_reason = "stop"
        try:
            async for sc in engine.stream_full(
                messages,
                model=model,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                tools=req.tools,
            ):
                if sc.content:
                    full_content += sc.content
                    content_chunk = ChatCompletionChunk(
                        id=chunk_id,
                        model=model,
                        choices=[StreamChoice(delta=DeltaMessage(content=sc.content))],
                    )
                    yield f"data: {content_chunk.model_dump_json()}\n\n"
                if sc.tool_calls:
                    tc_chunk = ChatCompletionChunk(
                        id=chunk_id,
                        model=model,
                        choices=[
                            StreamChoice(delta=DeltaMessage(tool_calls=sc.tool_calls))
                        ],
                    )
                    yield f"data: {tc_chunk.model_dump_json()}\n\n"
                if sc.finish_reason:
                    finish_reason = sc.finish_reason
        except Exception as exc:
            import logging

            logging.getLogger("openjarvis.server").error(
                "Tool stream error: %s",
                exc,
                exc_info=True,
            )
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content=f"\n\nError during generation: {exc}",
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return

        import json as _json

        finish_data = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[StreamChoice(delta=DeltaMessage(), finish_reason=finish_reason)],
        )
        finish_dict = _json.loads(finish_data.model_dump_json())
        # Tag the finish chunk with the engine label, matching _handle_stream
        # so UI/telemetry consumers see the same field on the tools path.
        finish_dict.setdefault("telemetry", {})
        finish_dict["telemetry"]["engine"] = telemetry_engine
        if complexity_info is not None:
            finish_dict["complexity"] = complexity_info.model_dump()
        yield f"data: {_json.dumps(finish_dict)}\n\n"
        if full_content:
            _record_completed_exchange(
                memory_service,
                query_text,
                full_content,
                bus=bus,
                source="server.chat.stream",
            )
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


async def _handle_stream(
    engine,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    trace_store=None,
    app_config=None,
    bus=None,
    memory_service=None,
):
    """Stream response using SSE format.

    This no-agent fallback streams straight from the engine, bypassing the
    ``TraceCollector``. When *trace_store* is set we accumulate the streamed
    tokens and record a minimal ``Trace`` once the stream completes
    successfully.
    """
    import time

    from openjarvis.server.cloud_router import stream_cloud, stream_local

    messages = _to_messages(req.messages)
    messages = _ensure_identity_prompt(messages, app_config, model=model, compact=True)
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"

    # Last user message — recorded as the trace query.
    query_text = ""
    for _m in reversed(req.messages):
        if _m.role == "user" and _m.content:
            query_text = _m.content
            break

    # Route directly to the right backend — bypasses engine routing entirely
    # so broken MultiEngine state can never misdirect requests.
    use_cloud = await asyncio.to_thread(_uses_direct_cloud_router, engine, model)
    telemetry_engine = (
        "cloud" if use_cloud else (_engine_key_for_model(engine, model) or "ollama")
    )

    async def generate():
        started_at = time.time()
        full_content = ""
        # Start with the configured route, then correct it below if the
        # MultiEngine safety path deliberately bypasses that route.
        actual_telemetry_engine = telemetry_engine
        # Send role chunk first
        first_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[
                StreamChoice(
                    delta=DeltaMessage(role="assistant"),
                )
            ],
        )
        yield f"data: {first_chunk.model_dump_json()}\n\n"

        try:
            # Cloud models → direct cloud API (reads keys from disk).
            # Local models → engine.stream() first so mock engines work in
            # tests.  Fall back to stream_local() only when the engine would
            # mis-route the request to a cloud backend (MultiEngine routing
            # confusion), which is detected by checking the routed engine's
            # is_cloud attribute.
            if use_cloud:
                token_iter = stream_cloud(
                    model, messages, req.temperature, req.max_tokens
                )
            else:
                # Use engine.stream() by default (preserves mock-engine
                # compatibility in tests).  Only fall back to stream_local()
                # when a real MultiEngine would mis-route the local model to a
                # cloud backend — detected via isinstance so mocks are not
                # accidentally matched.
                _use_local_fallback = False
                try:
                    from openjarvis.engine.multi import MultiEngine

                    _inner = getattr(engine, "_inner", engine)
                    if isinstance(_inner, MultiEngine):
                        _routed = _inner._engine_for(model)
                        if _routed is not None and getattr(_routed, "is_cloud", False):
                            _use_local_fallback = True
                except Exception:
                    pass
                if _use_local_fallback:
                    actual_telemetry_engine = "ollama"
                    token_iter = stream_local(
                        model, messages, req.temperature, req.max_tokens
                    )
                else:
                    token_iter = engine.stream(
                        messages,
                        model=model,
                        temperature=req.temperature,
                        max_tokens=req.max_tokens,
                    )
            async for token in token_iter:
                full_content += token
                chunk = ChatCompletionChunk(
                    id=chunk_id,
                    model=model,
                    choices=[
                        StreamChoice(
                            delta=DeltaMessage(content=token),
                        )
                    ],
                )
                yield f"data: {chunk.model_dump_json()}\n\n"
        except Exception as exc:
            # Surface errors as a content chunk so the frontend can
            # display them instead of silently failing.
            import logging

            logging.getLogger("openjarvis.server").error(
                "Stream error: %s",
                exc,
                exc_info=True,
            )
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content=f"\n\nError during generation: {exc}",
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return

        # Record a trace for the completed stream (best-effort; never breaks
        # the response). Mirrors the agent path so streamed chats also
        # populate traces.db.
        if trace_store is not None and full_content:
            from openjarvis.traces.collector import record_response_trace

            record_response_trace(
                trace_store,
                query=query_text,
                result=full_content,
                model=model,
                engine=actual_telemetry_engine,
                started_at=started_at,
                ended_at=time.time(),
            )

        if full_content:
            _record_completed_exchange(
                memory_service,
                query_text,
                full_content,
                bus=bus,
                source="server.chat.stream",
            )

        # Send finish chunk with usage data if available
        import json as _json

        finish_data = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[
                StreamChoice(
                    delta=DeltaMessage(),
                    finish_reason="stop",
                )
            ],
        )
        finish_dict = _json.loads(finish_data.model_dump_json())

        # Tag the finish chunk with the backend that actually yielded tokens,
        # including the explicit local fallback around a stale MultiEngine map.
        finish_dict.setdefault("telemetry", {})
        finish_dict["telemetry"]["engine"] = actual_telemetry_engine

        if complexity_info is not None:
            finish_dict["complexity"] = complexity_info.model_dump()

        yield f"data: {_json.dumps(finish_dict)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.get("/v1/models")
async def list_models(request: Request) -> ModelListResponse:
    """List selectable engine models for the installed-model picker.

    Direct cloud models live in the Cloud Models tab. Models advertised by a
    configured LiteLLM engine remain here because LiteLLM owns their routing
    and may use provider-qualified IDs that resemble OpenRouter IDs.
    """
    import os

    from openjarvis.server.cloud_router import (
        cloud_key_status,
        get_provider,
        is_cloud_model,
        list_local_models,
    )

    # Prefer engine.list_models() so mock engines work in tests.
    # Filter out direct-cloud model IDs that may appear via MultiEngine, but
    # retain provider-qualified IDs owned by configured engines like LiteLLM or NIM.
    # Fall back to direct Ollama query only when the engine returns nothing.
    engine = request.app.state.engine
    all_ids = await asyncio.to_thread(engine.list_models)
    known_models = set(all_ids)
    model_ids = [
        m
        for m in all_ids
        if not is_cloud_model(m)
        or _engine_key_for_model(engine, m) in ("litellm", "nim")
        or _local_engine_advertises(engine, m, known_models=known_models)
    ]
    if not model_ids:
        model_ids = await list_local_models()

    # Keep embed-only models out of the chat model picker. They still work for
    # memory/retrieval via the embedder path; putting them in /v1/models made
    # the UI auto-select nomic-embed-text and fail every generation with 400.
    model_ids = [m for m in model_ids if not is_embed_only_model(m)]

    default_cloud_model = os.environ.get("FRIDAY_CLOUD_MODEL", "").strip()
    if default_cloud_model and is_cloud_model(default_cloud_model):
        provider_env = {
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "google": "GEMINI_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
            "minimax": "MINIMAX_API_KEY",
            "atlascloud": "ATLASCLOUD_API_KEY",
        }
        env_name = provider_env.get(get_provider(default_cloud_model) or "")
        if env_name and cloud_key_status().get(env_name):
            model_ids = [default_cloud_model] + [
                model for model in model_ids if model != default_cloud_model
            ]

    # Prefer an explicitly configured cloud default. Otherwise use the
    # server's configured model, which is the existing local default.
    preferred_model = default_cloud_model if default_cloud_model in model_ids else ""
    active_model = getattr(request.app.state, "model", "")
    if not preferred_model and active_model and active_model in model_ids:
        preferred_model = active_model
    if preferred_model:
        model_ids = [preferred_model] + [m for m in model_ids if m != preferred_model]

    return ModelListResponse(
        data=[
            ModelObject(
                id=mid,
                owned_by=(
                    _engine_key_for_model(engine, mid)
                    if _engine_key_for_model(engine, mid) in ("litellm", "nim")
                    else "openjarvis"
                ),
            )
            for mid in model_ids
        ],
    )


@router.get("/v1/preferences/model")
async def get_model_preference() -> dict[str, str]:
    """Return the saved model name without exposing provider credentials."""
    from openjarvis.core.model_preference import get_selected_model

    return {"model": get_selected_model()}


@router.put("/v1/preferences/model")
async def put_model_preference(request: Request) -> dict[str, str]:
    """Persist the selected model identifier outside the repository."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON request") from None
    model = body.get("model") if isinstance(body, dict) else None
    if not isinstance(model, str):
        raise HTTPException(status_code=400, detail="Field 'model' is required.")

    from openjarvis.core.model_preference import save_selected_model

    try:
        saved_model = save_selected_model(model)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"model": saved_model}


@router.post("/v1/models/pull")
async def pull_model(request: Request):
    """Pull / download a model from the Ollama registry."""
    body = await request.json()
    model_name = body.get("model", "").strip()
    if not model_name:
        raise HTTPException(status_code=400, detail="'model' field is required")

    host = _ollama_model_host(request.app.state.engine)
    if host is None:
        raise HTTPException(
            status_code=501,
            detail="Model pulling is only supported with the Ollama engine",
        )

    import httpx as _httpx

    try:
        async with _httpx.AsyncClient(base_url=host, timeout=600.0) as client:
            resp = await client.post(
                "/api/pull",
                json={"name": model_name, "stream": False},
            )
        resp.raise_for_status()
    except (_httpx.ConnectError, _httpx.TimeoutException) as exc:
        raise HTTPException(status_code=502, detail=f"Ollama unreachable: {exc}")
    except _httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=exc.response.status_code,
            detail=f"Ollama error: {exc.response.text[:300]}",
        )

    return {"status": "ok", "model": model_name}


@router.delete("/v1/models/{model_name:path}")
async def delete_model(model_name: str, request: Request):
    """Delete a model from Ollama."""
    host = _ollama_model_host(request.app.state.engine, model_name=model_name)
    if host is None:
        raise HTTPException(
            status_code=501,
            detail="Model deletion requires an unambiguous Ollama host",
        )

    import httpx as _httpx

    try:
        async with _httpx.AsyncClient(base_url=host, timeout=30.0) as client:
            resp = await client.request(
                "DELETE",
                "/api/delete",
                json={"name": model_name},
            )
        resp.raise_for_status()
    except (_httpx.ConnectError, _httpx.TimeoutException) as exc:
        raise HTTPException(status_code=502, detail=f"Ollama unreachable: {exc}")
    except _httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=exc.response.status_code,
            detail=f"Ollama error: {exc.response.text[:300]}",
        )

    return {"status": "deleted", "model": model_name}


@router.post("/v1/cloud/reload")
async def reload_cloud_engine(request: Request):
    """Hot-reload cloud API keys and (re-)initialize the cloud engine.

    Called by the desktop app immediately after the user saves a cloud API
    key so that cloud models become available without a full app restart.
    """
    import os

    submitted_keys: dict[str, str] | None = None
    try:
        body = await request.json()
        raw_keys = body.get("keys") if isinstance(body, dict) else None
        if isinstance(raw_keys, dict):
            submitted_keys = {
                str(k): str(v)
                for k, v in raw_keys.items()
                if str(k).endswith("_API_KEY")
            }
    except Exception:
        submitted_keys = None

    if submitted_keys is not None:
        for key, value in submitted_keys.items():
            if value:
                os.environ[key] = value
            else:
                os.environ.pop(key, None)
    else:
        # Compatibility fallback for non-desktop/manual configurations.
        keys_path = get_config_dir() / "cloud-keys.env"
        if keys_path.exists():
            for raw_line in keys_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    val = v.strip()
                    if (val.startswith('"') and val.endswith('"')) or (
                        val.startswith("'") and val.endswith("'")
                    ):
                        if len(val) >= 2:
                            val = val[1:-1]
                    os.environ[k.strip()] = val

    return await _reload_cloud_engine(request)


async def _reload_cloud_engine(request: Request):
    """Build and install a CloudEngine from the current process keys."""
    # Try to build a fresh CloudEngine.
    try:
        from openjarvis.engine.cloud import CloudEngine
        from openjarvis.engine.multi import MultiEngine

        cloud = CloudEngine()
        if not cloud.health():
            return {
                "status": "no_cloud",
                "message": "No cloud models available (check API keys)",
            }
    except Exception as exc:
        return {"status": "error", "message": str(exc)}

    # Locate the innermost engine, working through InstrumentedEngine layers.
    outer = request.app.state.engine
    inner = getattr(outer, "_inner", outer)

    if isinstance(inner, MultiEngine):
        # Replace or insert the cloud entry in the existing MultiEngine.
        new_engines = [(k, e) for k, e in inner._engines if k != "cloud"]
        new_engines.append(("cloud", cloud))
        inner._engines = new_engines
        inner._refresh_map()
    else:
        # Wrap the existing engine (which may be security-wrapped) with a new
        # MultiEngine that includes the cloud engine.
        engine_name = getattr(request.app.state, "engine_name", "local")
        new_multi = MultiEngine([(engine_name, inner), ("cloud", cloud)])
        if hasattr(outer, "_inner"):
            outer._inner = new_multi
        else:
            request.app.state.engine = new_multi
        request.app.state.engine_name = "multi"

    return {"status": "ok", "message": "Cloud engine reloaded"}


@router.get("/v1/system/stats")
async def system_stats():
    """Return lightweight CPU/RAM/disk percentages using psutil if installed.

    Returns nulls gracefully when psutil is unavailable. Never exposes process
    lists or file paths.
    """
    try:
        import psutil
    except ImportError:
        return {"cpu_percent": None, "ram_percent": None, "disk_percent": None}

    try:
        cpu = psutil.cpu_percent(interval=None)
    except Exception:
        cpu = None
    try:
        ram = psutil.virtual_memory().percent
    except Exception:
        ram = None
    try:
        disk = psutil.disk_usage("/").percent
    except Exception:
        disk = None
    return {"cpu_percent": cpu, "ram_percent": ram, "disk_percent": disk}


@router.get("/v1/tasks/summary")
async def tasks_summary(limit: int = 3):
    """Return the top N open personal tasks (read-only) reusing TaskTrackerTool."""
    from openjarvis.tools.task_tracker import TaskTrackerTool

    tool = TaskTrackerTool()
    res = tool.execute(action="list")
    if not res.success or not res.content or res.content.strip() == "No open tasks.":
        return {"tasks": []}
    lines = [line.strip() for line in res.content.splitlines() if line.strip()]
    cap = max(1, min(10, limit))
    return {"tasks": lines[:cap]}


@router.get("/v1/desktop/level")
async def desktop_get_level():
    """Return the effective desktop control level and kill-switch state."""
    from openjarvis.core.config import load_config
    from openjarvis.tools._desktop_policy import (
        get_effective_desktop_level,
        is_kill_switch_active,
    )

    cfg = load_config()
    return {
        "level": get_effective_desktop_level(cfg),
        "kill_switch": is_kill_switch_active(),
    }


@router.post("/v1/desktop/level")
async def desktop_set_level(request: Request):
    """Set the in-session desktop control level (0-3)."""
    from openjarvis.tools._desktop_policy import set_session_desktop_level

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON request") from None
    level = body.get("level") if isinstance(body, dict) else None
    if isinstance(level, bool) or level not in {0, 1, 2, 3}:
        raise HTTPException(status_code=400, detail="level must be 0, 1, 2, or 3")
    set_session_desktop_level(int(level))
    return {"level": int(level), "kill_switch": False}


@router.post("/v1/desktop/stop")
async def desktop_stop():
    """Activate the kill switch and immediately drop level to 0."""
    from openjarvis.tools._desktop_policy import (
        log_desktop_action,
        trigger_kill_switch,
    )

    trigger_kill_switch()
    log_desktop_action("kill_switch", "stop", approved=True, status="stopped")
    return {"level": 0, "kill_switch": True}


@router.get("/v1/desktop/log")
async def desktop_audit_log(limit: int = 20):
    """Return recent sanitized entries from the desktop audit log."""
    from openjarvis.tools._desktop_policy import read_desktop_audit_log

    return {"entries": read_desktop_audit_log(limit=max(1, min(100, limit)))}


@router.get("/v1/friday/tools")
async def friday_tools():
    """Return the exact tool list and capability line wired to the Friday agent."""
    from openjarvis.agents.tool_resolver import ensure_registries_populated
    from openjarvis.core.config import load_config
    from openjarvis.core.friday_tools import (
        friday_capability_prompt,
        get_friday_tool_names,
    )
    from openjarvis.tools._desktop_policy import get_effective_desktop_level

    ensure_registries_populated()
    cfg = load_config()
    level = get_effective_desktop_level(cfg)
    tools = list(get_friday_tool_names(level))
    return {
        "desktop_level": level,
        "tools": tools,
        "capability_line": friday_capability_prompt(level),
    }


@router.get("/v1/daemon/status")
async def daemon_status_endpoint():
    """Return local background voice daemon status (localhost only)."""
    import time

    from openjarvis.core.config import load_config
    from openjarvis.core.utils import process_alive
    from openjarvis.daemon.pipeline import daemon_pid_path
    from openjarvis.daemon.runtime import active_voice_floor_owner, read_daemon_state
    from openjarvis.daemon.wake_word import detector_for_wake_word, parse_wake_words

    pid_path = daemon_pid_path()
    pid = None
    running = False
    if pid_path.exists():
        try:
            candidate = int(pid_path.read_text(encoding="utf-8").strip())
            if candidate > 0 and process_alive(candidate):
                pid = candidate
                running = True
        except (OSError, ValueError):
            pass

    state = read_daemon_state()
    cfg = load_config()
    wake_words = list(parse_wake_words(getattr(cfg.daemon, "wake_words", "friday")))
    started_at = float(state.get("started_at") or 0.0) if running else 0.0
    uptime_seconds = max(0, int(time.time() - started_at)) if started_at > 0 else 0
    floor_owner = active_voice_floor_owner(state)
    return {
        "running": running,
        "pid": pid,
        "uptime_seconds": uptime_seconds,
        "voice_state": state.get("voice_state", "listening") if running else "stopped",
        "voice_floor_owner": floor_owner,
        "voice_floor_active": floor_owner != "none",
        "wake_words": wake_words,
        "detectors": {w: detector_for_wake_word(w) for w in wake_words},
        "ram_mb": state.get("ram_mb") if running else None,
        "last_caption": state.get("last_caption", "") if running else "",
        "last_reply": state.get("last_reply", "") if running else "",
        "last_event_at": state.get("last_event_at", 0.0) if running else 0.0,
    }


@router.post("/v1/daemon/control")
async def daemon_control_endpoint(request: Request):
    """Apply runtime control actions to the background voice daemon state."""
    from openjarvis.daemon.runtime import (
        claim_voice_floor,
        read_daemon_state,
        release_voice_floor,
        write_daemon_state,
    )

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON request") from None

    action = (
        str(body.get("action", "") if isinstance(body, dict) else "").strip().lower()
    )
    state = read_daemon_state()

    if action == "voice_on":
        state["voice_state"] = "listening"
    elif action == "voice_off" or action == "pause_all":
        state["voice_state"] = "paused"
    elif action in {"page_voice_start", "page_voice_end"}:
        if action == "page_voice_start":
            ok, st = claim_voice_floor("page", ttl_seconds=15.0)
            return {"ok": ok, "action": action, "state": st}
        st = release_voice_floor("page")
        return {"ok": True, "action": action, "state": st}
    else:
        raise HTTPException(status_code=400, detail=f"Unknown daemon action: {action}")

    write_daemon_state(state)
    return {"ok": True, "action": action, "state": state}


@router.post("/v1/friday/agent")
async def friday_agent_endpoint(request: Request):
    """Unified general look -> act -> check -> next agent endpoint for /friday & daemon."""
    from openjarvis.agents.general_pc_agent import (
        GeneralPCAgentLoop,
        is_single_clear_command,
        requires_high_risk_confirmation,
    )
    from openjarvis.tools._desktop_policy import get_effective_desktop_level

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON request") from None

    goal = str(body.get("text", "") if isinstance(body, dict) else "").strip()
    plan_approved = bool(
        body.get("plan_approved", False) if isinstance(body, dict) else False
    )
    high_risk_confirmed = bool(
        body.get("high_risk_confirmed", False) if isinstance(body, dict) else False
    )
    if not goal:
        raise HTTPException(status_code=400, detail="Field 'text' is required")

    from openjarvis.core.config import load_config

    level = get_effective_desktop_level(load_config())

    if requires_high_risk_confirmation(goal) and not high_risk_confirmed:
        return {
            "ok": False,
            "needs_approval": True,
            "approval_kind": "high_risk",
            "reply": f"Separate confirmation required before: '{goal}'.",
            "level": level,
            "trace": [],
        }

    if not is_single_clear_command(goal) and not plan_approved:
        return {
            "ok": False,
            "needs_approval": True,
            "approval_kind": "plan",
            "reply": f"Multi-step plan requires approval before running: '{goal}'.",
            "level": level,
            "trace": [],
        }

    # For single clear commands, reuse the existing fast-path handler first.
    if is_single_clear_command(goal):
        cmd_res = await friday_command(request)
        if isinstance(cmd_res, dict) and cmd_res.get("matched"):
            return {
                "ok": bool(cmd_res.get("success", False)),
                "reply": str(cmd_res.get("reply") or cmd_res.get("content") or ""),
                "needs_approval": bool(cmd_res.get("needs_approval", False)),
                "level": level,
                "trace": [],
            }

    from openjarvis.tools.friday_registered_tools import ActiveWindowTool

    def _exec_registered(tool_name: str, args: dict[str, Any]) -> tuple[bool, str]:
        import openjarvis.tools  # noqa: F401
        from openjarvis.core.registry import ToolRegistry

        if not ToolRegistry.contains(tool_name):
            return False, f"Tool '{tool_name}' is not registered."
        tool = ToolRegistry.create(tool_name)
        res = tool.execute(**args)
        return bool(res.success), str(res.content or "")

    loop = GeneralPCAgentLoop(
        execute_tool=_exec_registered,
        look_fn=lambda: (
            True,
            str(ActiveWindowTool(desktop_level=max(1, level)).execute().content or ""),
        ),
    )
    out = loop.run(
        goal,
        plan_approved=plan_approved,
        high_risk_confirmed=high_risk_confirmed,
    )
    return {
        "ok": out.ok,
        "reply": out.reply,
        "steps_run": out.steps_run,
        "needs_approval": out.needs_approval,
        "approval_kind": out.approval_kind,
        "level": level,
        "trace": out.trace,
    }


@router.get("/v1/friday/skills")
async def friday_skills_endpoint():
    """Return all dynamically discovered skills (user dir + my_skills) for voice & UI."""
    from openjarvis.skills.voice_skills import discover_all_voice_skills

    _mgr, skills = discover_all_voice_skills()
    return {
        "count": len(skills),
        "skills": [
            {
                "name": s.name,
                "description": s.description,
                "tools": list(s.tools),
                "aliases": list(s.aliases),
            }
            for s in skills
        ],
    }


@router.post("/v1/friday/command")
async def friday_command(request: Request):
    """Execute a fast deterministic English/Roman Urdu command using real tools.

    Enforces desktop level gates (0-3) and approval callbacks. Unmatched text
    returns ``{"matched": false}`` so the caller falls through to the LLM agent.
    """
    import os

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON request") from None

    text = str(body.get("text", "") if isinstance(body, dict) else "").strip()
    approved = bool(body.get("approved", False) if isinstance(body, dict) else False)
    if not text:
        return {"matched": False}

    from openjarvis.core.config import load_config
    from openjarvis.core.persona import persona_settings
    from openjarvis.tools._desktop_policy import (
        check_level,
        get_effective_desktop_level,
    )
    from openjarvis.tools.intent_router import format_multi_outcome, route_intents
    from openjarvis.tools.media_control import MediaControlTool
    from openjarvis.tools.open_app import OpenAppTool
    from openjarvis.tools.open_file import OpenFileTool
    from openjarvis.tools.open_meteo_weather import OpenMeteoWeatherTool
    from openjarvis.tools.open_url import OpenUrlTool
    from openjarvis.tools.task_tracker import TaskTrackerTool
    from openjarvis.tools.window_control import WindowControlTool

    cfg = load_config()
    level = get_effective_desktop_level(cfg)
    _enabled, _user_name, honorific, _brevity = persona_settings(cfg)
    city = str(getattr(getattr(cfg, "persona", None), "city", "") or "")
    desktop = getattr(cfg, "desktop", None)
    folder_aliases = getattr(desktop, "folder_aliases", None) if desktop else None

    from openjarvis.skills.voice_skills import (
        discover_all_voice_skills,
        is_list_skills_query,
        match_voice_skill,
    )

    # Check dynamic skill list & matching first so phrases like "repo health check chalao"
    # match real skills instead of falling into generic open_app("repo health check").
    _mgr, all_skills = discover_all_voice_skills()
    if is_list_skills_query(text):
        if not all_skills:
            msg = f"No skills are installed yet, {honorific}."
        else:
            names = ", ".join(s.name for s in all_skills)
            msg = f"I have {len(all_skills)} skills available: {names}."
        return {
            "matched": True,
            "needs_approval": False,
            "success": True,
            "tool_name": "skill_list",
            "reply": msg,
            "content": msg,
            "action_log": f"skill_list -> {len(all_skills)} skill(s)",
            "level": level,
        }

    intents = route_intents(text, folder_aliases=folder_aliases, city=city)
    priority_intent = bool(
        intents
        and (
            intents[0].tool_name == "standup"
            or (
                intents[0].tool_name == "task_tracker"
                and intents[0].arguments.get("action") == "add"
            )
        )
    )
    skill_match = None if priority_intent else match_voice_skill(text, all_skills)

    async def _execute_skill(skill_name: str) -> dict[str, Any]:
        from openjarvis.skills.runtime import run_discovered_skill
        from openjarvis.skills.voice_skills import summarize_skill_output

        skill_result = await asyncio.to_thread(
            run_discovered_skill,
            skill_name,
            approved=approved,
        )
        if skill_result.get("needs_approval"):
            return {
                "matched": True,
                "needs_approval": True,
                "approval_prompt": skill_result.get("approval_prompt"),
                "tool_name": "skill_run",
                "action_log": f"skill_run -> {skill_name}: awaiting approval",
                "level": level,
            }
        full_output = str(skill_result.get("output") or skill_result.get("error") or "")
        msg, details = summarize_skill_output(
            skill_name, full_output, honorific=honorific
        )
        return {
            "matched": True,
            "needs_approval": False,
            "success": bool(skill_result.get("ok")),
            "tool_name": "skill_run",
            "reply": msg,
            "content": details,
            "details": details,
            "action_log": (
                f"skill_run -> {skill_name}: "
                f"{'ok' if skill_result.get('ok') else 'failed'}"
            ),
            "level": level,
        }

    if skill_match is not None and skill_match.status == "ambiguous":
        opts = " or ".join(c.name for c in skill_match.candidates[:3])
        msg = f"Which skill did you mean, {honorific}: {opts}?"
        return {
            "matched": True,
            "needs_approval": False,
            "success": True,
            "tool_name": "skill_clarify",
            "reply": msg,
            "content": msg,
            "action_log": "skill_match -> ambiguous",
            "level": level,
        }
    if (
        skill_match is not None
        and skill_match.status == "matched"
        and skill_match.skill is not None
    ):
        s_name = skill_match.skill.name
        return await _execute_skill(s_name)

    if not intents:
        return {"matched": False}

    outcomes: list[tuple[Any, bool, str]] = []
    for intent in intents:
        level_err = check_level(intent.min_level, level)
        if level_err:
            outcomes.append((intent, False, level_err))
            break

        if intent.requires_approval and not approved:
            target = str(
                intent.arguments.get("target") or intent.arguments.get("title") or ""
            )
            return {
                "matched": True,
                "needs_approval": True,
                "approval_prompt": intent.approval_prompt,
                "tool_name": intent.tool_name,
                "arguments": intent.arguments,
                "action_log": f"{intent.tool_name} -> {target}: awaiting approval",
                "level": level,
            }

        if intent.tool_name == "open_app":
            from openjarvis.tools._desktop_policy import is_kill_switch_active

            allow_actions = bool(
                getattr(desktop, "allow_actions", False)
                or os.environ.get("FRIDAY_ALLOW_ACTIONS", "").strip().lower()
                in {"1", "true", "yes"}
            )
            open_app_level = 0 if is_kill_switch_active() else max(1, level)
            tool = OpenAppTool(
                allowed_dirs=getattr(desktop, "allowed_dirs", None),
                desktop_level=open_app_level,
                allow_actions=allow_actions,
                approval_callback=(lambda _p: approved),
                recent_items=getattr(desktop, "recent_items", None),
                folder_aliases=folder_aliases,
            )
            result = tool.execute(**intent.arguments)
        elif intent.tool_name == "open_file":
            result = OpenFileTool(desktop_level=level).execute(**intent.arguments)
        elif intent.tool_name == "open_url":
            result = OpenUrlTool(desktop_level=level).execute(**intent.arguments)
        elif intent.tool_name == "media_control":
            result = MediaControlTool(desktop_level=level).execute(**intent.arguments)
        elif intent.tool_name == "window_control":
            result = WindowControlTool(
                desktop_level=level,
                approval_callback=(lambda _p: approved),
            ).execute(**intent.arguments)
        elif intent.tool_name == "task_tracker":
            result = TaskTrackerTool().execute(**intent.arguments)
        elif intent.tool_name == "weather":
            result = OpenMeteoWeatherTool(
                default_city=city, honorific=honorific
            ).execute(**intent.arguments)
        elif intent.tool_name == "skill_run":
            skill_name = str(intent.arguments.get("skill", "")).strip()
            return await _execute_skill(skill_name)
        elif intent.tool_name == "standup":

            def _run_standup() -> str:
                from openjarvis.core.model_preference import get_selected_model
                from openjarvis.sdk import Jarvis

                selected_model = get_selected_model() or None
                jarvis = Jarvis(model=selected_model) if selected_model else Jarvis()
                with jarvis as assistant:
                    return assistant.ask(
                        "standup",
                        agent="dev_standup",
                        tools=["task_tracker", "github_repos"],
                    )

            try:
                full_output = await asyncio.to_thread(_run_standup)
            except Exception as exc:
                logging.getLogger("openjarvis.server").warning(
                    "Friday standup model unavailable (%s); using deterministic data.",
                    type(exc).__name__,
                )
                try:
                    from openjarvis.agents.dev_standup import (
                        deterministic_standup_from_tools,
                    )

                    full_output = await asyncio.to_thread(
                        deterministic_standup_from_tools
                    )
                except Exception as fallback_exc:
                    logging.getLogger("openjarvis.server").warning(
                        "Friday deterministic standup failed (%s).",
                        type(fallback_exc).__name__,
                    )
                    full_output = (
                        "Tasks: unavailable.\n"
                        "Repositories: unavailable.\n"
                        "IT News: unavailable."
                    )
            from openjarvis.skills.voice_skills import summarize_skill_output

            msg, details = summarize_skill_output(
                "dev_standup", full_output, honorific=honorific
            )
            return {
                "matched": True,
                "needs_approval": False,
                "success": True,
                "tool_name": "standup",
                "reply": msg,
                "content": details,
                "details": details,
                "action_log": "standup -> dev_standup: completed",
                "action_logs": ["standup -> dev_standup: completed"],
                "level": level,
            }
        elif intent.tool_name == "window_list":
            from openjarvis.tools.friday_registered_tools import WindowListTool

            result = WindowListTool(desktop_level=level).execute()
        elif intent.tool_name == "active_window":
            from openjarvis.tools.friday_registered_tools import ActiveWindowTool

            result = ActiveWindowTool(desktop_level=level).execute()
        elif intent.tool_name == "screen_look":
            from openjarvis.tools.window_awareness import describe_screen_with_consent

            res_sl = describe_screen_with_consent(
                scope=str(intent.arguments.get("scope", "active_window")),
                desktop_level=level,
                voice_approved=approved,
                card_approved=approved,
            )
            from openjarvis.core.types import ToolResult

            result = ToolResult(
                success=bool(res_sl.get("ok")),
                content=str(
                    res_sl.get("description")
                    or res_sl.get("note")
                    or res_sl.get("reason")
                    or ""
                ),
            )
        elif intent.tool_name == "clarify":
            prompt = str(
                intent.arguments.get("prompt", "What would you like me to open, sir?")
            )
            return {
                "matched": True,
                "needs_approval": False,
                "success": True,
                "tool_name": "clarify",
                "reply": prompt,
                "content": prompt,
                "action_log": "router -> awaiting target",
                "action_logs": ["router -> awaiting target"],
                "level": level,
            }
        else:
            continue

        outcomes.append((intent, bool(result.success), str(result.content or "")))
        if not result.success:
            break

    if not outcomes:
        return {"matched": False}

    reply, logs = format_multi_outcome(outcomes, honorific=honorific)
    return {
        "matched": True,
        "needs_approval": False,
        "success": all(ok for _i, ok, _c in outcomes),
        "tool_name": outcomes[0][0].tool_name,
        "reply": reply,
        "content": "\n".join(c for _i, _ok, c in outcomes),
        "action_log": " | ".join(logs),
        "action_logs": logs,
        "level": level,
    }


@router.get("/v1/cloud/free-models")
async def cloud_free_models(
    tools_only: bool = False,
    refresh: bool = False,
):
    """Return the cached/live list of free OpenRouter models (no key required)."""
    from openjarvis.engine.openrouter_free_models import (
        get_free_models,
        to_openrouter_model_id,
    )

    models, source = get_free_models(refresh=refresh, tools_only=tools_only)
    return {
        "source": source,
        "models": [
            {**m.to_dict(), "routed_id": to_openrouter_model_id(m.id)} for m in models
        ],
    }


@router.get("/v1/cloud/keys/status")
async def cloud_key_status():
    """Return cloud provider-key presence for the web model picker.

    The values are booleans only; provider secrets stay in server memory or
    the configured local cloud-keys file and are never returned to clients.
    """
    from openjarvis.server.cloud_router import cloud_key_status as get_status

    return get_status()


@router.get("/v1/cloud/groq/models")
async def groq_cloud_models():
    """Return Groq chat models without exposing the server-side API key."""
    import os

    from openjarvis.server.cloud_router import _load_keys

    effective_key = _load_keys().get("GROQ_API_KEY", "")
    if effective_key:
        os.environ["GROQ_API_KEY"] = effective_key
    if not os.environ.get("GROQ_API_KEY", "").strip():
        return {
            "configured": False,
            "message": "Set GROQ_API_KEY and restart",
            "models": [],
        }

    import httpx

    from openjarvis.speech.groq import list_groq_chat_models

    try:
        model_ids = await asyncio.to_thread(list_groq_chat_models)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=502, detail=f"Unable to load Groq models: {exc}"
        ) from None
    except httpx.HTTPError:
        raise HTTPException(
            status_code=502,
            detail="Unable to reach the Groq models API; check the server connection.",
        ) from None
    return {
        "configured": True,
        "models": [
            {"id": f"groq/{model_id}", "desc": "Groq chat model"}
            for model_id in model_ids
        ],
    }


@router.post("/v1/cloud/keys")
async def save_cloud_key(request: Request):
    """Save a provider key on this machine and refresh the cloud engine."""
    import os

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(
            status_code=400, detail="Invalid cloud key request"
        ) from None

    key_name = body.get("keyName") if isinstance(body, dict) else None
    key_value = body.get("keyValue") if isinstance(body, dict) else None
    if not isinstance(key_name, str) or not isinstance(key_value, str):
        raise HTTPException(status_code=400, detail="Invalid cloud key request")
    if len(key_value) > 8192:
        raise HTTPException(status_code=400, detail="API key is too long")

    from openjarvis.server.cloud_router import save_cloud_key as persist_key

    try:
        persist_key(key_name, key_value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    # Ensure the environment value used by the engine matches the saved value.
    value = key_value.strip()
    if value:
        os.environ[key_name] = value
    else:
        os.environ.pop(key_name, None)
    reload_result = await _reload_cloud_engine(request)
    return {
        "status": "saved",
        "configured": bool(value),
        "engine_reloaded": reload_result.get("status") == "ok",
    }


@router.get("/v1/savings")
async def savings(request: Request):
    """Return savings summary compared to cloud providers.

    Only includes telemetry from the current server session so that
    counters start at zero each time a new model + agent is launched.
    """
    from openjarvis.core.config import DEFAULT_CONFIG_DIR
    from openjarvis.server.savings import compute_savings, savings_to_dict
    from openjarvis.telemetry.aggregator import TelemetryAggregator

    db_path = DEFAULT_CONFIG_DIR / "telemetry.db"
    if not db_path.exists():
        empty = compute_savings(0, 0, 0)
        return savings_to_dict(empty)

    session_start = getattr(request.app.state, "session_start", None)

    agg = TelemetryAggregator(db_path)
    try:
        # current_methodology_only excludes pre-fix legacy rows from
        # the leaderboard's per-token efficiency numerator/denominator
        # — see the comment on _time_filter for the bimodal-Wh/token
        # background.
        summary = agg.summary(since=session_start, current_methodology_only=True)
        # Exclude cloud model tokens from savings — only local
        # inference counts toward cost savings.
        _cloud_prefixes = (
            "gpt-",
            "o1-",
            "o3-",
            "o4-",
            "claude-",
            "gemini-",
            "openrouter/",
        )
        local_models = [
            m
            for m in summary.per_model
            if not any(m.model_id.startswith(p) for p in _cloud_prefixes)
        ]
        result = compute_savings(
            prompt_tokens=sum(m.prompt_tokens for m in local_models),
            completion_tokens=sum(m.completion_tokens for m in local_models),
            total_calls=sum(m.call_count for m in local_models),
            session_start=session_start if session_start else 0.0,
            prompt_tokens_evaluated=sum(
                m.prompt_tokens_evaluated for m in local_models
            ),
        )
        return savings_to_dict(result)
    finally:
        agg.close()


@router.post("/v1/telemetry/reset")
async def reset_telemetry():
    """Clear all stored telemetry records.

    Useful after updating token-counting methodology — clears
    historical records that were computed under the old rules so
    that the savings dashboard and leaderboard submissions start
    fresh with corrected values.
    """
    from openjarvis.core.config import DEFAULT_CONFIG_DIR
    from openjarvis.telemetry.aggregator import TelemetryAggregator

    db_path = DEFAULT_CONFIG_DIR / "telemetry.db"
    if not db_path.exists():
        return {"status": "ok", "records_cleared": 0}

    agg = TelemetryAggregator(db_path)
    try:
        count = agg.clear()
    finally:
        agg.close()
    return {"status": "ok", "records_cleared": count}


@router.get("/v1/info")
async def server_info(request: Request):
    """Return server configuration: model, agent, engine."""
    agent = getattr(request.app.state, "agent", None)
    agent_id = getattr(agent, "agent_id", None) if agent else None
    # Fall back to configured agent name if agent didn't instantiate
    if agent_id is None:
        agent_id = getattr(request.app.state, "agent_name", None)
    config = getattr(request.app.state, "config", None)
    if config is None:
        from openjarvis.core.config import load_config

        config = load_config()
    persona = getattr(config, "persona", None)
    user_name = str(getattr(persona, "user_name", "Zain") or "Zain").strip()
    return {
        "model": getattr(request.app.state, "model", ""),
        "agent": agent_id,
        "engine": getattr(request.app.state, "engine_name", ""),
        "user_name": user_name or "Zain",
    }


@router.get("/health")
async def health(request: Request):
    """Health check endpoint."""
    engine = request.app.state.engine
    healthy = engine.health()
    if not healthy:
        raise HTTPException(status_code=503, detail="Engine unhealthy")
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Channel endpoints
# ---------------------------------------------------------------------------


@router.get("/v1/channels")
async def list_channels(request: Request):
    """List available messaging channels."""
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        return {"channels": [], "message": "Channel bridge not configured"}
    channels = bridge.list_channels()
    return {"channels": channels, "status": bridge.status().value}


@router.post("/v1/channels/send")
async def channel_send(request: Request):
    """Send a message to a channel."""
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        raise HTTPException(status_code=503, detail="Channel bridge not configured")

    body = await request.json()
    channel_name = body.get("channel", "")
    content = body.get("content", "")
    conversation_id = body.get("conversation_id", "")

    if not channel_name or not content:
        raise HTTPException(
            status_code=400,
            detail="'channel' and 'content' are required",
        )

    ok = bridge.send(channel_name, content, conversation_id=conversation_id)
    if not ok:
        raise HTTPException(status_code=502, detail="Failed to send message")
    return {"status": "sent", "channel": channel_name}


@router.get("/v1/channels/status")
async def channel_status(request: Request):
    """Return channel bridge connection status."""
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        return {"status": "not_configured"}
    return {"status": bridge.status().value}


# ---------------------------------------------------------------------------
# Security scan endpoint
# ---------------------------------------------------------------------------


@router.get("/v1/security/scan")
async def security_scan():
    """Run a read-only security environment audit and return findings."""
    from openjarvis.cli.scan_cmd import PrivacyScanner

    scanner = PrivacyScanner()
    results = await asyncio.to_thread(scanner.run_all)
    return {
        "has_warnings": any(r.status == "warn" for r in results),
        "has_failures": any(r.status == "fail" for r in results),
        "findings": [
            {
                "name": r.name,
                "status": r.status,
                "message": r.message,
                "platform": r.platform,
            }
            for r in results
        ],
    }


__all__ = ["router"]
