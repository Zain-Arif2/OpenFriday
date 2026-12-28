"""Tests for the server-side model preference."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server.routes import router


def test_model_preference_persists_only_the_model_name(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    saved = client.put(
        "/v1/preferences/model",
        json={"model": "  groq/meta-llama/model-id  "},
    )

    assert saved.status_code == 200
    assert saved.json() == {"model": "groq/meta-llama/model-id"}
    assert (tmp_path / "selected-model").read_text(encoding="utf-8") == (
        "groq/meta-llama/model-id"
    )
    assert client.get("/v1/preferences/model").json() == {
        "model": "groq/meta-llama/model-id"
    }


def test_model_preference_rejects_credentials(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    app = FastAPI()
    app.include_router(router)
    response = TestClient(app).put(
        "/v1/preferences/model",
        json={"model": "gsk_test_credential"},
    )

    assert response.status_code == 400
    assert "credential" in response.json()["detail"].lower()
    assert not (tmp_path / "selected-model").exists()
