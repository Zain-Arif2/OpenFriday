"""Persist the model selected in the OpenFriday UI."""

from __future__ import annotations

import re
from pathlib import Path

from openjarvis.core.paths import get_config_dir
from openjarvis.security.file_utils import secure_write_text

_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/+-]{0,255}$")
_CREDENTIAL_PREFIXES = ("gsk_", "sk-", "ghp_", "gho_", "github_pat_", "AIza")


def _preference_path() -> Path:
    return get_config_dir() / "selected-model"


def validate_model_name(model: str) -> str:
    """Normalize and validate a model identifier before persisting it."""
    normalized = model.strip()
    if not normalized:
        raise ValueError("Model name must not be empty")
    if not _MODEL_NAME.fullmatch(normalized):
        raise ValueError("Model name contains unsupported characters")
    if normalized.lower().startswith(_CREDENTIAL_PREFIXES):
        raise ValueError("A credential cannot be saved as a model name")
    return normalized


def get_selected_model() -> str:
    """Return the saved model identifier, or an empty string when unset."""
    path = _preference_path()
    try:
        raw_model = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    return validate_model_name(raw_model)


def save_selected_model(model: str) -> str:
    """Persist only a validated model identifier outside the repository."""
    normalized = validate_model_name(model)
    secure_write_text(_preference_path(), normalized, mode=0o600)
    return normalized


__all__ = ["get_selected_model", "save_selected_model", "validate_model_name"]
