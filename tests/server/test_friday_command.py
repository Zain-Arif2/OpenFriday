"""Backend integration tests for POST /v1/friday/command real payloads."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.core.config import JarvisConfig
from openjarvis.server.routes import router


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_friday_command_executes_open_chrome_folder_weather_and_compound(
    client: TestClient,
) -> None:
    cfg = JarvisConfig()
    cfg.desktop.level = 1

    with (
        patch("openjarvis.core.config.load_config", return_value=cfg),
        patch("openjarvis.tools.open_app.subprocess.Popen") as popen_mock,
        patch(
            "openjarvis.tools.open_app.shutil.which", return_value=r"C:\Apps\chrome.exe"
        ),
        patch("openjarvis.tools.open_app.os.startfile", create=True) as startfile_mock,
        patch(
            "openjarvis.tools.open_app.webbrowser.open", return_value=True
        ) as wb_mock,
    ):
        r1 = client.post("/v1/friday/command", json={"text": "open chrome"})
        assert r1.status_code == 200
        assert r1.json()["matched"] is True
        assert r1.json()["success"] is True

        r2 = client.post("/v1/friday/command", json={"text": "open the working folder"})
        assert r2.status_code == 200
        assert r2.json()["matched"] is True
        assert r2.json()["success"] is True

        r3 = client.post("/v1/friday/command", json={"text": "open weather"})
        assert r3.status_code == 200
        assert r3.json()["matched"] is True
        assert r3.json()["success"] is True

        r4 = client.post(
            "/v1/friday/command",
            json={"text": "Friday please open Chrome and weather"},
        )
        assert r4.status_code == 200
        assert r4.json()["matched"] is True
        assert r4.json()["success"] is True
        assert len(r4.json()["action_logs"]) == 2

        r5 = client.post("/v1/friday/command", json={"text": "tell me a bedtime story"})
        assert r5.status_code == 200
        assert r5.json() == {"matched": False}

    assert popen_mock.call_count == 2
    assert startfile_mock.call_count == 1
    assert wb_mock.call_count == 2


@pytest.mark.parametrize(
    "phrase",
    [
        "Give me my briefing.",
        "Give me today briefing",
        "Give me today a briefing.",
        "Can I get my briefing?",
        "Give me My Briefing!",
        "today's briefing",
        "daily briefing",
        "morning briefing",
        "aaj ki briefing do",
    ],
)
def test_friday_briefing_phrases_use_dev_standup_and_saved_model(
    client: TestClient, phrase: str
) -> None:
    with (
        patch("openjarvis.sdk.Jarvis") as assistant,
        patch(
            "openjarvis.core.model_preference.get_selected_model",
            return_value="groq/meta-llama/saved-model",
        ),
    ):
        instance = assistant.return_value.__enter__.return_value
        instance.ask.return_value = (
            "Tasks: nothing to report.\nRepositories: nothing to report."
        )
        response = client.post(
            "/v1/friday/command",
            json={"text": phrase},
        )

    assert response.status_code == 200
    assert response.json()["tool_name"] == "standup"
    assistant.assert_called_once_with(model="groq/meta-llama/saved-model")
    instance.ask.assert_called_once_with(
        "standup", agent="dev_standup", tools=["task_tracker", "github_repos"]
    )


def test_friday_definition_question_is_not_routed_to_standup(
    client: TestClient,
) -> None:
    response = client.post(
        "/v1/friday/command",
        json={"text": "What is a briefing?"},
    )

    assert response.status_code == 200
    assert response.json() == {"matched": False}


def test_friday_standup_uses_deterministic_data_if_model_initialization_fails(
    client: TestClient,
) -> None:
    deterministic_output = (
        "Tasks: aabbccdd Review README\nRepositories: ActualRepo\nIT News: unavailable."
    )
    with (
        patch(
            "openjarvis.sdk.Jarvis",
            side_effect=RuntimeError("Ollama returned 404: model was not found"),
        ),
        patch(
            "openjarvis.core.model_preference.get_selected_model",
            return_value="",
        ),
        patch(
            "openjarvis.agents.dev_standup.deterministic_standup_from_tools",
            return_value=deterministic_output,
        ),
    ):
        response = client.post(
            "/v1/friday/command",
            json={"text": "Give me today a briefing."},
        )

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["tool_name"] == "standup"
    assert response.json()["content"] == deterministic_output
    assert "Ollama returned 404" not in response.text


def test_friday_add_task_and_extra_request_asks_before_saving(
    client: TestClient,
) -> None:
    with patch("openjarvis.tools.task_tracker.TaskTrackerTool.execute") as execute:
        response = client.post(
            "/v1/friday/command",
            json={"text": "Add a task and record a demo video"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["matched"] is True
    assert data["needs_approval"] is True
    assert data["tool_name"] == "task_tracker"
    assert data["arguments"] == {
        "action": "add",
        "title": "record a demo video",
    }
    assert execute.call_count == 0
