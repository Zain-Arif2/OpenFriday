"""Tests for Ollama runtime option wiring (num_ctx / num_gpu)."""

from __future__ import annotations

from pathlib import Path

from openjarvis.core.config import JarvisConfig, load_config
from openjarvis.core.registry import EngineRegistry
from openjarvis.engine._discovery import _make_engine
from openjarvis.engine.ollama import (
    OllamaEngine,
    _default_num_ctx,
    _ollama_request_options,
)


def test_with_explicit_runtime_kwargs() -> None:
    opts = _ollama_request_options(
        temperature=0.5,
        max_tokens=512,
        kwargs={"num_ctx": 64000, "num_gpu": 12},
    )
    assert opts["num_ctx"] == 64000
    assert opts["num_gpu"] == 12


def test_default_num_ctx_when_omitted(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("JARVIS_NUM_CTX", "24576")
    opts = _ollama_request_options(
        temperature=0.7,
        max_tokens=1024,
        kwargs={},
    )
    assert opts["num_ctx"] == 24576
    assert "num_gpu" not in opts


def test_friday_preset_uses_4096_context_and_environment_overrides(
    monkeypatch,
) -> None:  # noqa: ANN001
    monkeypatch.delenv("JARVIS_NUM_CTX", raising=False)
    preset = (
        Path(__file__).parents[2]
        / "configs"
        / "openjarvis"
        / "examples"
        / "friday.toml"
    )
    config = load_config(preset)
    EngineRegistry.register_value("ollama", OllamaEngine)
    engine = _make_engine("ollama", config)
    try:
        assert config.engine.ollama.num_ctx == 4096
        assert engine._num_ctx == 4096
        assert _default_num_ctx(engine._num_ctx) == 4096

        monkeypatch.setenv("JARVIS_NUM_CTX", "8192")
        assert _default_num_ctx(engine._num_ctx) == 8192
    finally:
        engine.close()


def test_non_friday_config_keeps_upstream_context_default(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.delenv("JARVIS_NUM_CTX", raising=False)
    config = JarvisConfig()
    EngineRegistry.register_value("ollama", OllamaEngine)
    engine = _make_engine("ollama", config)
    try:
        assert config.engine.ollama.num_ctx is None
        assert engine._num_ctx == 16384
        assert _default_num_ctx() == 16384
    finally:
        engine.close()
