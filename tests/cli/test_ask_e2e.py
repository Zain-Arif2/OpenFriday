"""End-to-end tests for ``jarvis ask``."""

from __future__ import annotations

import importlib
import json
import logging
from pathlib import Path
from unittest import mock

import pytest
from click.testing import CliRunner

from openjarvis.cli import cli
from openjarvis.core.config import JarvisConfig
from openjarvis.engine._base import EngineProviderError

# Import the actual module (not the Click command attribute)
_ask_mod = importlib.import_module("openjarvis.cli.ask")


def _mock_engine_response():
    """Return a mock engine that generates a fixed response."""
    return {
        "content": "The answer is 4.",
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "total_tokens": 15,
        },
        "model": "test-model",
        "finish_reason": "stop",
    }


def _patch_ask(
    monkeypatch, tmp_path, *, engine_result=None, engine_error=None, no_engine=False
):
    """Set up common mocks for ask tests."""
    # Re-register SimpleAgent after the autouse `_clean_registries` conftest
    # fixture clears it. ``JarvisConfig().agent.default_agent`` defaults to
    # ``"simple"``, so ``jarvis ask "..."`` (no --agent) routes through it.
    from openjarvis.agents.simple import SimpleAgent
    from openjarvis.core.registry import AgentRegistry

    if not AgentRegistry.contains("simple"):
        AgentRegistry.register_value("simple", SimpleAgent)

    cfg = JarvisConfig()
    cfg.telemetry.db_path = str(tmp_path / "telemetry.db")
    cfg.traces.enabled = False

    monkeypatch.setattr(_ask_mod, "load_config", lambda: cfg)

    if no_engine:
        monkeypatch.setattr(_ask_mod, "get_engine", lambda *a, **kw: None)
    else:
        fake_engine = mock.MagicMock()
        fake_engine.engine_id = "mock"
        fake_engine.health.return_value = True
        fake_engine.generate.return_value = engine_result or _mock_engine_response()
        if engine_error is not None:
            fake_engine.generate.side_effect = engine_error
        fake_engine.list_models.return_value = ["test-model"]
        monkeypatch.setattr(
            _ask_mod,
            "get_engine",
            lambda *a, **kw: ("mock", fake_engine),
        )
        monkeypatch.setattr(
            _ask_mod,
            "discover_engines",
            lambda c: [("mock", fake_engine)],
        )
        monkeypatch.setattr(
            _ask_mod,
            "discover_models",
            lambda e: {"mock": ["test-model"]},
        )


class TestAskCommand:
    def test_basic_response(self, monkeypatch, tmp_path: Path) -> None:
        _patch_ask(monkeypatch, tmp_path)
        result = CliRunner().invoke(cli, ["ask", "What is 2+2?"])
        assert result.exit_code == 0
        assert "OPENFRIDAY" in result.output
        assert "The answer is 4" in result.output

    def test_quiet_suppresses_startup_banner(self, monkeypatch, tmp_path: Path) -> None:
        _patch_ask(monkeypatch, tmp_path)
        result = CliRunner().invoke(cli, ["--quiet", "ask", "What is 2+2?"])
        assert result.exit_code == 0
        assert "OPENFRIDAY" not in result.output

    def test_no_engine_error(self, monkeypatch, tmp_path: Path) -> None:
        _patch_ask(monkeypatch, tmp_path, no_engine=True)
        result = CliRunner().invoke(cli, ["ask", "Hello"])
        assert result.exit_code != 0

    def test_model_override(self, monkeypatch, tmp_path: Path) -> None:
        _patch_ask(monkeypatch, tmp_path)
        result = CliRunner().invoke(cli, ["ask", "-m", "custom-model", "Hello"])
        assert result.exit_code == 0

    def test_openrouter_provider_error_is_friendly_and_has_no_traceback(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        _patch_ask(
            monkeypatch,
            tmp_path,
            engine_error=EngineProviderError(
                "OpenRouter rejected the request (400): model unavailable. "
                "Model: openrouter/google/gemma:free."
            ),
        )
        result = CliRunner().invoke(cli, ["ask", "--agent", "simple", "Hello"])
        assert result.exit_code == 1
        assert "OpenRouter rejected the request (400)" in result.output
        assert "Traceback" not in result.output
        assert "ollama serve" not in result.output

    @pytest.mark.parametrize(
        ("option", "message"),
        [
            ("--model=", "Please pass a model id with --model."),
            ("--agent=", "Please pass an agent id with --agent."),
        ],
    )
    def test_empty_model_or_agent_exits_friendly(
        self, option: str, message: str
    ) -> None:
        result = CliRunner().invoke(cli, ["ask", option, "Hello"])
        assert result.exit_code == 1
        assert message in result.output
        assert "Traceback" not in result.output

    def test_json_output(self, monkeypatch, tmp_path: Path) -> None:
        _patch_ask(monkeypatch, tmp_path)
        cfg = _ask_mod.load_config()

        # A startup warning (e.g. missing openjarvis_rust) goes to stderr and
        # must not end up in the JSON on stdout (#1115).
        def _load_config_with_warning():
            logging.getLogger("openjarvis.security").warning(
                "Failed to set up rate limiter"
            )
            return cfg

        monkeypatch.setattr(_ask_mod, "load_config", _load_config_with_warning)
        result = CliRunner().invoke(cli, ["ask", "--json", "Hello"])
        assert result.exit_code == 0
        assert "Failed to set up rate limiter" in result.stderr
        data = json.loads(result.stdout)
        assert "content" in data

    def test_telemetry_recorded(self, monkeypatch, tmp_path: Path) -> None:
        _patch_ask(monkeypatch, tmp_path)
        CliRunner().invoke(cli, ["ask", "Hello"])
        db_path = tmp_path / "telemetry.db"
        assert db_path.exists()
