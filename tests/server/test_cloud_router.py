"""Regression tests for cloud provider detection and model ID normalization."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from openjarvis.core.types import Message
from openjarvis.server import cloud_router


@pytest.mark.parametrize(
    "model",
    ["gpt-oss", "gpt-oss:20b", "gpt-oss:120b", "gpt-oss-20b", "gpt-oss-120b"],
)
def test_gpt_oss_is_local(model):
    assert cloud_router.get_provider(model) is None
    assert not cloud_router.is_cloud_model(model)


@pytest.mark.parametrize(
    "model,provider",
    [
        ("gpt-4o", "openai"),
        ("claude-sonnet-4-20250514", "anthropic"),
        ("gemini-2.5-pro", "google"),
        ("groq/llama-3.3-70b-versatile", "groq"),
        ("openai/gpt-oss-20b", "openrouter"),
        ("openrouter/openai/gpt-oss-120b", "openrouter"),
        ("atlascloud/openai/gpt-oss-120b", "atlascloud"),
    ],
)
def test_cloud_models_keep_their_provider(model, provider):
    assert cloud_router.get_provider(model) == provider
    assert cloud_router.is_cloud_model(model)


def test_get_provider_detects_bare_openrouter_id():
    assert cloud_router.get_provider("anthropic/claude-haiku-4.5") == "openrouter"


def test_get_provider_detects_litellm_prefixed_openrouter_id():
    model = "openrouter/anthropic/claude-haiku-4.5"
    assert cloud_router.get_provider(model) == "openrouter"


@pytest.mark.parametrize(
    "requested_model,expected_forwarded_model",
    [
        ("anthropic/claude-haiku-4.5", "anthropic/claude-haiku-4.5"),
        ("openrouter/anthropic/claude-haiku-4.5", "anthropic/claude-haiku-4.5"),
        ("openrouter/auto", "openrouter/auto"),
    ],
)
@pytest.mark.asyncio
async def test_stream_cloud_normalizes_openrouter_model_before_forwarding(
    monkeypatch, requested_model, expected_forwarded_model
):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    captured: dict[str, str] = {}

    async def fake_stream_openai(model, messages, temperature, max_tokens, **kwargs):
        captured["model"] = model
        yield "ok"

    monkeypatch.setattr(cloud_router, "_stream_openai", fake_stream_openai)

    tokens = [
        token
        async for token in cloud_router.stream_cloud(
            requested_model, [Message(role="user", content="hi")]
        )
    ]

    assert tokens == ["ok"]
    assert captured["model"] == expected_forwarded_model


@pytest.mark.asyncio
async def test_groq_model_routes_to_groq_openai_compatible_api(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "server-only-test-key")
    captured: dict = {}

    async def fake_stream_openai(model, messages, temperature, max_tokens, **kwargs):
        captured.update(model=model, **kwargs)
        yield "ok"

    monkeypatch.setattr(cloud_router, "_stream_openai", fake_stream_openai)

    result = [
        token
        async for token in cloud_router.stream_cloud(
            "groq/llama-3.3-70b-versatile",
            [Message(role="user", content="hello")],
        )
    ]

    assert result == ["ok"]
    assert captured == {
        "model": "llama-3.3-70b-versatile",
        "base_url": "https://api.groq.com/openai/v1",
        "api_key_name": "GROQ_API_KEY",
    }


@pytest.mark.asyncio
async def test_groq_chat_http_failure_is_clear_and_does_not_echo_key(monkeypatch):
    secret = "server-only-test-key"
    monkeypatch.setenv("GROQ_API_KEY", secret)
    captured: dict = {}

    class FakeResponse:
        status_code = 401

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            request = httpx.Request(
                "POST", "https://api.groq.com/openai/v1/chat/completions"
            )
            response = httpx.Response(401, request=request)
            raise httpx.HTTPStatusError(
                "Unauthorized", request=request, response=response
            )

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            captured.update(kwargs)
            return FakeResponse()

    monkeypatch.setattr(
        cloud_router.httpx, "AsyncClient", lambda **_kwargs: FakeClient()
    )

    with pytest.raises(
        ValueError, match="Groq rejected the request \\(HTTP 401\\)"
    ) as exc:
        async for _ in cloud_router.stream_cloud(
            "groq/llama-3.3-70b-versatile",
            [Message(role="user", content="hello")],
        ):
            pass

    assert secret not in str(exc.value)
    assert captured["headers"]["Authorization"] == f"Bearer {secret}"


def test_groq_key_persists_locally_and_is_loaded(tmp_path, monkeypatch):
    env_file = tmp_path / "cloud-keys.env"
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", env_file)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    cloud_router.save_cloud_key("GROQ_API_KEY", "  local-groq-test-key  ")

    assert cloud_router._load_keys()["GROQ_API_KEY"] == "local-groq-test-key"
    assert cloud_router.cloud_key_status()["GROQ_API_KEY"] is True
    assert env_file.read_text(encoding="utf-8") == (
        'GROQ_API_KEY="local-groq-test-key"\n'
    )
    assert os.environ["GROQ_API_KEY"] == "local-groq-test-key"
    assert "local-groq-test-key" not in str(cloud_router.cloud_key_status())

    cloud_router.save_cloud_key("GROQ_API_KEY", "")
    assert cloud_router.cloud_key_status()["GROQ_API_KEY"] is False


@pytest.mark.parametrize("value", ["key\ninjected=value", "key\tvalue", "key\x7fvalue"])
def test_save_cloud_key_rejects_control_characters(value, tmp_path, monkeypatch):
    env_file = tmp_path / "cloud-keys.env"
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", env_file)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    with pytest.raises(ValueError, match="must not contain control characters"):
        cloud_router.save_cloud_key("GROQ_API_KEY", value)

    assert not env_file.exists()
    assert "GROQ_API_KEY" not in os.environ


@pytest.mark.asyncio
async def test_gui_openrouter_stream_sends_only_supported_chat_fields(
    monkeypatch,
):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    captured: dict = {}

    class FakeResponse:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            return None

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"ok"}}]}'
            yield "data: [DONE]"

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url, **kwargs):
            captured.update(method=method, url=url, **kwargs)
            return FakeResponse()

    monkeypatch.setattr(
        cloud_router.httpx, "AsyncClient", lambda **_kwargs: FakeClient()
    )
    messages = [
        Message(role="system", content="Friday"),
        Message(role="user", content="hi"),
    ]

    tokens = [
        token
        async for token in cloud_router.stream_cloud(
            "openrouter/anthropic/claude-sonnet-4.5", messages, 0.4, 777
        )
    ]

    assert tokens == ["ok"]
    assert captured["json"] == {
        "model": "anthropic/claude-sonnet-4.5",
        "messages": [
            {"role": "system", "content": "Friday"},
            {"role": "user", "content": "hi"},
        ],
        "temperature": 0.4,
        "max_tokens": 777,
        "stream": True,
    }
    assert set(captured["json"]) == {
        "model",
        "messages",
        "temperature",
        "max_tokens",
        "stream",
    }


@pytest.mark.asyncio
async def test_gui_reasoning_retry_happens_once_and_streams_once(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("FRIDAY_CLOUD_REASONING", "low")
    requests: list[dict] = []

    class FakeResponse:
        def __init__(self, status_code):
            self.status_code = status_code
            self.loaded = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            if self.status_code >= 400:
                request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
                response = httpx.Response(self.status_code, request=request)
                raise httpx.HTTPStatusError(
                    "HTTP 400", request=request, response=response
                )

        async def aread(self):
            self.loaded = True
            return b'{"error":{"message":"Reasoning option unsupported"}}'

        def json(self):
            return {"error": {"message": "Reasoning option unsupported"}}

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"first"}}]}'
            yield 'data: {"choices":[{"delta":{"content":" second"}}]}'
            yield "data: [DONE]"

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            requests.append(kwargs["json"].copy())
            return FakeResponse(400 if len(requests) == 1 else 200)

    monkeypatch.setattr(
        cloud_router.httpx, "AsyncClient", lambda **_kwargs: FakeClient()
    )

    tokens = [
        token
        async for token in cloud_router.stream_cloud(
            "openrouter/deepseek/deepseek-r1-0528",
            [Message(role="user", content="hi")],
        )
    ]

    assert tokens == ["first", " second"]
    assert len(requests) == 2
    assert requests[0]["reasoning"] == {"effort": "low"}
    assert "reasoning" not in requests[1]


def test_openrouter_http_error_shows_message_and_code_without_metadata(caplog):
    response = httpx.Response(
        400,
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        json={
            "error": {
                "message": "The selected model needs an account setting.",
                "code": "privacy_required",
                "metadata": {"raw": "private prompt content"},
            }
        },
    )

    error = cloud_router._openrouter_http_error(response, "openrouter/auto")

    assert "The selected model needs an account setting." in str(error)
    assert "code: privacy_required" in str(error)
    assert "private prompt content" not in str(error)
    assert "private prompt content" not in caplog.text


@pytest.mark.asyncio
async def test_openrouter_stream_reads_error_body_before_parsing(monkeypatch, caplog):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    class FakeResponse:
        status_code = 400
        loaded = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            request = httpx.Request(
                "POST", "https://openrouter.ai/api/v1/chat/completions"
            )
            response = httpx.Response(400, request=request)
            raise httpx.HTTPStatusError("HTTP 400", request=request, response=response)

        async def aread(self):
            self.loaded = True
            return (
                b'{"error":{"message":"Model needs privacy approval.",'
                b'"code":"privacy_required"}}'
            )

        def json(self):
            assert self.loaded
            return {
                "error": {
                    "message": "Model needs privacy approval.",
                    "code": "privacy_required",
                    "metadata": {"prompt": "must not appear"},
                }
            }

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(
        cloud_router.httpx, "AsyncClient", lambda **_kwargs: FakeClient()
    )

    with pytest.raises(ValueError, match="privacy_required") as raised:
        async for _ in cloud_router._stream_openai(
            "openrouter/auto",
            [Message(role="user", content="hello")],
            0.7,
            1024,
            base_url="https://openrouter.ai/api/v1",
            api_key_name="OPENROUTER_API_KEY",
        ):
            pass

    assert "Model needs privacy approval." in str(raised.value)
    assert "must not appear" not in str(raised.value)
    assert "must not appear" not in caplog.text


def test_save_cloud_key_persists_locally_without_exposing_status(
    tmp_path, monkeypatch
):
    path = tmp_path / "openfriday" / "cloud-keys.env"
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", path)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    cloud_router.save_cloud_key("OPENROUTER_API_KEY", "dummy-local-test-value")

    assert cloud_router.cloud_key_status()["OPENROUTER_API_KEY"] is True
    assert path.exists()
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0

    cloud_router.save_cloud_key("OPENROUTER_API_KEY", "")

    assert cloud_router.cloud_key_status()["OPENROUTER_API_KEY"] is False


def test_saved_cloud_key_is_loaded_into_server_environment(tmp_path, monkeypatch):
    path = tmp_path / "cloud-keys.env"
    path.write_text('OPENROUTER_API_KEY="dummy-test-secret"\n', encoding="utf-8")
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", path)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    cloud_router.load_cloud_keys_into_environment()

    assert os.environ["OPENROUTER_API_KEY"] == "dummy-test-secret"


def test_load_keys_strips_enclosing_quotes(tmp_path, monkeypatch):
    env_file = tmp_path / "cloud-keys.env"
    env_file.write_text(
        'OPENAI_API_KEY="sk-proj-double-quoted"\n'
        "ANTHROPIC_API_KEY='sk-ant-single-quoted'\n"
        "GEMINI_API_KEY=unquoted-key\n"
        'OPENROUTER_API_KEY="sk-or-test"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", env_file)
    for k in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(k, raising=False)

    keys = cloud_router._load_keys()
    assert keys["OPENAI_API_KEY"] == "sk-proj-double-quoted"
    assert keys["ANTHROPIC_API_KEY"] == "sk-ant-single-quoted"
    assert keys["GEMINI_API_KEY"] == "unquoted-key"
    assert keys["OPENROUTER_API_KEY"] == "sk-or-test"


def test_load_keys_utf8_with_unicode_comments(tmp_path, monkeypatch):
    env_file = tmp_path / "cloud-keys.env"
    env_file.write_text(
        "# Clé API pour OpenAI 🔑\n"
        'OPENAI_API_KEY="sk-proj-unicode-ok"\n'
        "# 日本語コメント\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", env_file)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    keys = cloud_router._load_keys()
    assert keys["OPENAI_API_KEY"] == "sk-proj-unicode-ok"


def test_load_keys_edge_cases_and_empty_quotes(tmp_path, monkeypatch):
    env_file = tmp_path / "cloud-keys.env"
    env_file.write_text(
        'EMPTY_DOUBLE=""\nEMPTY_SINGLE=\'\'\nJUST_ONE=" \nMISMATCHED="test\'\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", env_file)

    keys = cloud_router._load_keys()
    assert keys["EMPTY_DOUBLE"] == ""
    assert keys["EMPTY_SINGLE"] == ""
    assert keys["JUST_ONE"] == '"'
    assert keys["MISMATCHED"] == "\"test'"


@pytest.mark.asyncio
@pytest.mark.parametrize("loader", ["router", "reload"])
async def test_cloud_key_file_is_utf8_with_windows_default_encoding(
    tmp_path, monkeypatch, loader
):
    """Both file-loading paths preserve quoted keys under a cp1252 locale."""
    env_file = tmp_path / "cloud-keys.env"
    env_file.write_bytes(
        (
            "# assistant ❤\n"
            'OPENAI_API_KEY="fake-openai-key"\n'
            "ANTHROPIC_API_KEY='fake-anthropic-key'\n"
        ).encode("utf-8")
    )
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        # Track originally absent keys too: the reload route writes os.environ.
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key, raising=False)
    original_read = Path.read_text

    def read_with_windows_default(path, encoding=None, errors=None):
        return original_read(path, encoding=encoding or "cp1252", errors=errors)

    monkeypatch.setattr(Path, "read_text", read_with_windows_default)
    if loader == "router":
        monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", env_file)
        keys = cloud_router._load_keys()
    else:
        from openjarvis.server import routes

        monkeypatch.setattr(routes, "get_config_dir", lambda: tmp_path)
        cloud = MagicMock()
        cloud.health.return_value = False
        monkeypatch.setattr("openjarvis.engine.cloud.CloudEngine", lambda: cloud)
        request = SimpleNamespace(json=AsyncMock(return_value={}))
        result = await routes.reload_cloud_engine(request)
        assert result["status"] == "no_cloud"
        keys = os.environ

    assert keys["OPENAI_API_KEY"] == "fake-openai-key"
    assert keys["ANTHROPIC_API_KEY"] == "fake-anthropic-key"


@pytest.mark.asyncio
async def test_local_ollama_accepts_scheme_less_ollama_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OLLAMA_HOST in Ollama's own form (no scheme) must still reach Ollama.

    list_local_models() swallows every error, so before the fix this returned
    an empty list with no sign of why.
    """
    import httpx
    import respx

    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:11434")
    assert cloud_router._ollama_host() == "http://127.0.0.1:11434"
    with respx.mock:
        respx.get("http://127.0.0.1:11434/api/tags").mock(
            return_value=httpx.Response(200, json={"models": [{"name": "qwen3.5:9b"}]})
        )
        assert await cloud_router.list_local_models() == ["qwen3.5:9b"]
