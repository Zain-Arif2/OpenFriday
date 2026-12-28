"""Tests for routing SDK cloud models through the server cloud router."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from openjarvis.core.config import JarvisConfig
from openjarvis.core.types import Message
from openjarvis.engine.cloud_router import CloudRouterEngine
from openjarvis.sdk import Jarvis


def test_cloud_router_engine_uses_existing_cloud_router(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def fake_stream_cloud(model, messages, temperature=0.7, max_tokens=1024):
        captured.update(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        yield "Groq "
        yield "reply"

    monkeypatch.setattr(
        "openjarvis.server.cloud_router.stream_cloud", fake_stream_cloud
    )

    result = CloudRouterEngine().generate(
        [Message(role="user", content="hello")],
        model="groq/meta-llama/model-id",
        temperature=0.2,
        max_tokens=64,
    )

    assert result["content"] == "Groq reply"
    assert captured["model"] == "groq/meta-llama/model-id"
    assert captured["temperature"] == 0.2
    assert captured["max_tokens"] == 64


def test_sdk_uses_saved_model_and_cloud_router_engine() -> None:
    fake_engine = SimpleNamespace(
        health=lambda: True,
        list_models=lambda: [],
        generate=lambda *args, **kwargs: {"content": "ok", "usage": {}},
        close=lambda: None,
    )
    security = SimpleNamespace(
        engine=fake_engine,
        audit_logger=None,
        capability_policy=None,
        rate_limiter=None,
    )

    with (
        patch(
            "openjarvis.core.model_preference.get_selected_model",
            return_value="groq/meta-llama/saved-model",
        ),
        patch(
            "openjarvis.engine.cloud_router.CloudRouterEngine",
            return_value=fake_engine,
        ) as engine_factory,
        patch("openjarvis.sdk.get_engine") as local_engine_factory,
        patch("openjarvis.security.setup_security", return_value=security),
    ):
        assistant = Jarvis(config=JarvisConfig())
        assistant._ensure_engine()
        assert assistant._resolve_model("standup") == "groq/meta-llama/saved-model"

    assert assistant._resolved_engine_key == "cloud_router"
    engine_factory.assert_called_once_with()
    local_engine_factory.assert_not_called()
    assistant.close()


def test_sdk_prefers_groq_when_no_model_is_saved_and_key_is_available() -> None:
    fake_engine = SimpleNamespace(
        health=lambda: True,
        list_models=lambda: [],
        generate=lambda *args, **kwargs: {"content": "ok", "usage": {}},
        close=lambda: None,
    )
    security = SimpleNamespace(
        engine=fake_engine,
        audit_logger=None,
        capability_policy=None,
        rate_limiter=None,
    )

    with (
        patch("openjarvis.core.model_preference.get_selected_model", return_value=""),
        patch(
            "openjarvis.server.cloud_router.cloud_key_status",
            return_value={"GROQ_API_KEY": True},
        ),
        patch(
            "openjarvis.engine.cloud_router.CloudRouterEngine",
            return_value=fake_engine,
        ) as engine_factory,
        patch("openjarvis.sdk.get_engine") as local_engine_factory,
        patch("openjarvis.security.setup_security", return_value=security),
    ):
        assistant = Jarvis(config=JarvisConfig())
        assistant._ensure_engine()
        assert assistant._resolve_model("standup") == "groq/llama-3.3-70b-versatile"

    assert assistant._resolved_engine_key == "cloud_router"
    engine_factory.assert_called_once_with()
    local_engine_factory.assert_not_called()
    assistant.close()


def test_sdk_passed_groq_model_never_checks_local_engine() -> None:
    fake_engine = SimpleNamespace(
        health=lambda: True,
        list_models=lambda: [],
        generate=lambda *args, **kwargs: {"content": "ok", "usage": {}},
        close=lambda: None,
    )
    security = SimpleNamespace(
        engine=fake_engine,
        audit_logger=None,
        capability_policy=None,
        rate_limiter=None,
    )

    with (
        patch("openjarvis.core.model_preference.get_selected_model", return_value=""),
        patch(
            "openjarvis.engine.cloud_router.CloudRouterEngine", return_value=fake_engine
        ),
        patch("openjarvis.sdk.get_engine") as local_engine_factory,
        patch("openjarvis.security.setup_security", return_value=security),
    ):
        assistant = Jarvis(
            config=JarvisConfig(),
            model="groq/meta-llama/passed-model",
        )
        assistant._ensure_engine()
        assert assistant._resolve_model("standup") == "groq/meta-llama/passed-model"

    local_engine_factory.assert_not_called()
    assistant.close()
