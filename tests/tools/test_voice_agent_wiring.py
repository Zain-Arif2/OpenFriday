"""Proof tests that voice phrases and multi-step requests hit the right endpoints."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.daemon.pipeline import dispatch_agent_local
from openjarvis.tools.intent_router import route_intents


@pytest.mark.parametrize(
    ("phrase", "expected_tool", "expected_args"),
    [
        ("triage my tasks", "skill_run", {"skill": "task-triage"}),
        ("check my repos", "skill_run", {"skill": "repo-health-check"}),
        ("give me my standup", "standup", {}),
    ],
)
def test_skill_and_standup_voice_phrases_route(
    phrase: str,
    expected_tool: str,
    expected_args: dict,
) -> None:
    intents = route_intents(phrase)
    assert len(intents) == 1
    assert intents[0].tool_name == expected_tool
    assert intents[0].arguments == expected_args


def test_dispatch_agent_local_calls_v1_friday_agent() -> None:
    fake_resp = MagicMock()
    fake_resp.json.return_value = {
        "ok": False,
        "needs_approval": True,
        "approval_kind": "plan",
    }
    fake_post = MagicMock(return_value=fake_resp)

    out = dispatch_agent_local(
        "open chrome then open Person 1",
        port=8000,
        plan_approved=True,
        http_post=fake_post,
    )
    assert out["approval_kind"] == "plan"
    called_url = fake_post.call_args.args[0]
    payload = fake_post.call_args.kwargs["json"]
    assert called_url == "http://127.0.0.1:8000/v1/friday/agent"
    assert payload["plan_approved"] is True
    assert payload["text"] == "open chrome then open Person 1"


def test_server_command_endpoint_proof_for_skills_and_standup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GITHUB_USER", raising=False)

    class _StubJarvis:
        def __enter__(self) -> _StubJarvis:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def ask(self, *_args: object, **_kwargs: object) -> str:
            return "Standup: review the top tasks and choose one repo to follow up."

    monkeypatch.setattr("openjarvis.sdk.Jarvis", _StubJarvis)
    from openjarvis.server.app import create_app

    client = TestClient(create_app(engine=MagicMock(), model="test-model"))

    for phrase, expected_text, expected_success in (
        ("triage my tasks", "no open tasks to triage", True),
        ("check my repos", "set github_user to your github username", False),
        ("give me my standup", "standup", True),
    ):
        r = client.post("/v1/friday/command", json={"text": phrase})
        assert r.status_code == 200
        data = r.json()
        assert data["matched"] is True
        assert data["success"] is expected_success
        assert expected_text in data["reply"].lower()

    # Multi-step phrase hits /v1/friday/agent and asks for plan approval first.
    ra = client.post(
        "/v1/friday/agent", json={"text": "open chrome then open Person 1"}
    )
    assert ra.status_code == 200
    assert ra.json()["needs_approval"] is True
    assert ra.json()["approval_kind"] == "plan"
