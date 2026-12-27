"""Tests for OpenRouter free-model discovery, caching, CLI, and 429 rotation."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from openjarvis.cli import cli
from openjarvis.engine.openrouter_free_models import (
    CACHE_TTL_SECONDS,
    RATE_LIMIT_EXHAUSTED_MESSAGE,
    call_with_rate_limit_rotation,
    filter_free_models,
    get_free_models,
    normalize_model_id,
    resolve_default_cloud_model,
)

SAMPLE_PAYLOAD = {
    "data": [
        {
            "id": "acme/free-tools:free",
            "context_length": 128000,
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["temperature", "tools"],
            "name": "Acme Free Tools",
        },
        {
            "id": "acme/zero-price",
            "context_length": 64000,
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["temperature"],
            "name": "Acme Zero Price",
        },
        {
            "id": "acme/paid-model",
            "context_length": 128000,
            "pricing": {"prompt": "0.0001", "completion": "0.0002"},
            "supported_parameters": ["tools"],
            "name": "Acme Paid",
        },
        {
            "id": "acme/tag-free:free",
            "context_length": 32000,
            "pricing": {"prompt": "0.0001", "completion": "0.0001"},
            "supported_parameters": ["tools"],
            "name": "Acme Tag Free",
        },
    ]
}


def test_filter_free_models_includes_free_tag_and_zero_price() -> None:
    models = filter_free_models(SAMPLE_PAYLOAD)
    ids = [m.id for m in models]
    assert "acme/free-tools:free" in ids
    assert "acme/zero-price" in ids
    assert "acme/tag-free:free" in ids
    assert "acme/paid-model" not in ids
    # Tool-capable sorted before non-tool
    by_id = {m.id: m for m in models}
    assert by_id["acme/free-tools:free"].tools is True
    assert by_id["acme/zero-price"].tools is False
    assert ids[0] == "acme/free-tools:free"


def test_cache_hit_and_expiry(tmp_path: Path) -> None:
    cache_file = tmp_path / "cache.json"
    calls = 0

    def fake_fetch():
        nonlocal calls
        calls += 1
        return SAMPLE_PAYLOAD

    models1, source1 = get_free_models(
        cache_path=cache_file, fetcher=fake_fetch, now=1000.0
    )
    assert source1 == "live"
    assert len(models1) == 3
    assert calls == 1

    # Within 6 hours -> cache hit
    models2, source2 = get_free_models(
        cache_path=cache_file, fetcher=fake_fetch, now=1000.0 + CACHE_TTL_SECONDS - 10
    )
    assert source2 == "cache"
    assert len(models2) == 3
    assert calls == 1

    # After 6 hours -> refetch
    models3, source3 = get_free_models(
        cache_path=cache_file, fetcher=fake_fetch, now=1000.0 + CACHE_TTL_SECONDS + 1
    )
    assert source3 == "live"
    assert len(models3) == 3
    assert calls == 2


def test_offline_fallback_when_fetch_fails(tmp_path: Path) -> None:
    def boom():
        raise RuntimeError("network offline")

    models, source = get_free_models(
        cache_path=tmp_path / "missing.json", fetcher=boom
    )
    assert source == "fallback"
    assert len(models) > 0
    assert any(m.tools for m in models)


def test_normalize_model_id_preserves_auto() -> None:
    assert normalize_model_id("openrouter/auto") == "openrouter/auto"
    assert normalize_model_id("openrouter/acme/m:free") == "acme/m:free"
    assert normalize_model_id("openrouter/openrouter/acme/m:free") == "acme/m:free"


class _Fake429(Exception):
    def __init__(self, retry_after: str | None = None) -> None:
        super().__init__("rate limited")
        self.status_code = 429
        headers = {"Retry-After": retry_after} if retry_after is not None else {}
        self.response = SimpleNamespace(status_code=429, headers=headers)


def test_429_rotates_with_retry_after_and_reports_switch() -> None:
    sleeps: list[float] = []
    switches: list[tuple[str, str]] = []
    attempts: list[str] = []

    def fake_call(model: str) -> str:
        attempts.append(model)
        if model == "m1:free":
            raise _Fake429(retry_after="2")
        return f"ok:{model}"

    result, used = call_with_rate_limit_rotation(
        fake_call,
        "m1:free",
        candidate_models=["m1:free", "m2:free", "m3:free"],
        sleep_fn=sleeps.append,
        on_switch=lambda old, new: switches.append((old, new)),
    )
    assert result == "ok:m2:free"
    assert used == "m2:free"
    assert sleeps == [2.0]
    assert switches == [("m1:free", "m2:free")]
    assert attempts == ["m1:free", "m2:free"]


def test_429_cap_reached_raises_clear_message() -> None:
    attempts: list[str] = []

    def always_429(model: str) -> str:
        attempts.append(model)
        raise _Fake429()

    with pytest.raises(RuntimeError, match=RATE_LIMIT_EXHAUSTED_MESSAGE):
        call_with_rate_limit_rotation(
            always_429,
            "m1:free",
            candidate_models=["m1:free", "m2:free", "m3:free", "m4:free", "m5:free"],
            max_rotations=3,
            sleep_fn=lambda _s: None,
        )
    # Initial attempt + 3 rotations = 4 total calls max
    assert len(attempts) == 4


def test_cloud_use_rejects_invalid_id_and_saves_valid_id(tmp_path: Path) -> None:
    models = filter_free_models(SAMPLE_PAYLOAD)
    runner = CliRunner()
    with (
        patch(
            "openjarvis.cli.cloud_cmd.get_free_models",
            return_value=(models, "live"),
        ),
        patch(
            "openjarvis.engine.openrouter_free_models.get_config_dir",
            return_value=tmp_path,
        ),
    ):
        bad = runner.invoke(cli, ["cloud", "use", "does/not-exist:free"])
        assert bad.exit_code == 1
        assert "Invalid free model id" in bad.output

        good = runner.invoke(cli, ["cloud", "use", "openrouter/acme/free-tools:free"])
        assert good.exit_code == 0, good.output
        assert "acme/free-tools:free" in good.output


def test_resolve_default_cloud_model_prefers_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("FRIDAY_CLOUD_MODEL", "openrouter/env-model:free")
    model_id, source = resolve_default_cloud_model()
    assert model_id == "openrouter/env-model:free"
    assert source == "FRIDAY_CLOUD_MODEL"


def test_to_openrouter_model_id_preserves_free_and_dedups_prefix() -> None:
    from openjarvis.engine.openrouter_free_models import to_openrouter_model_id

    assert (
        to_openrouter_model_id("nvidia/nemotron-3-ultra-550b-a55b:free")
        == "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"
    )
    assert (
        to_openrouter_model_id("openrouter/openrouter/google/gemma-3-27b-it:free")
        == "openrouter/google/gemma-3-27b-it:free"
    )
    assert to_openrouter_model_id("openrouter/auto") == "openrouter/auto"


def test_assert_free_model_id_refuses_paid_models() -> None:
    from openjarvis.engine.openrouter_free_models import (
        FreeModel,
        assert_free_model_id,
    )

    catalog = [
        *filter_free_models(SAMPLE_PAYLOAD),
        FreeModel(
            id="nvidia/nemotron-3-ultra-550b-a55b:free",
            context_length=131072,
            tools=True,
        ),
    ]
    assert (
        assert_free_model_id("nvidia/nemotron-3-ultra-550b-a55b:free", catalog=catalog)
        == "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"
    )
    assert (
        assert_free_model_id("acme/zero-price", catalog=catalog)
        == "openrouter/acme/zero-price"
    )
    with pytest.raises(ValueError, match="Refused non-free model"):
        assert_free_model_id("openai/gpt-4o", catalog=catalog)
    with pytest.raises(ValueError, match="not in the free OpenRouter catalog"):
        assert_free_model_id("does/not-exist:free", catalog=catalog)


def test_nim_engine_never_claims_openrouter_or_free_models() -> None:
    from openjarvis.engine.nim import NIMEngine

    engine = NIMEngine(host="https://integrate.api.nvidia.com")
    assert engine.can_serve("openrouter/nvidia/nemotron-3-ultra-550b-a55b:free") is False
    assert engine.can_serve("nvidia/nemotron-3-ultra-550b-a55b:free") is False


