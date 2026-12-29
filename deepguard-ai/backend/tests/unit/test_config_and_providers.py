"""Settings, missing keys and invalid provider configuration."""

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.llm import provider_factory as pf

PROJECT = Path(__file__).resolve().parents[3]


# ── 1. Configuration loading ─────────────────────────────────────────


def _settings_from(tmp_path, monkeypatch, text: str) -> Settings:
    for name in [n for n in os.environ if n.lower() in Settings.model_fields]:
        monkeypatch.delenv(name)
    env = tmp_path / ".env"
    env.write_text(text, encoding="utf-8")
    return Settings(_env_file=str(env))


def test_values_come_from_env_file(tmp_path, monkeypatch):
    s = _settings_from(tmp_path, monkeypatch, "GROQ_API_KEY=abc\nROUTER_MODEL=groq/x\nOFFLINE_MODE=true\n")
    assert (s.groq_api_key, s.router_model, s.offline_mode) == ("abc", "groq/x", True)


def test_environment_overrides_env_file(tmp_path, monkeypatch):
    _settings_from(tmp_path, monkeypatch, "ROUTER_MODEL=groq/from-file\n")
    monkeypatch.setenv("ROUTER_MODEL", "groq/from-env")
    assert Settings(_env_file=str(tmp_path / ".env")).router_model == "groq/from-env"


def test_unknown_env_names_do_not_stop_startup(tmp_path, monkeypatch):
    s = _settings_from(tmp_path, monkeypatch, "CEREBRAS_API_KEY=old\n")
    assert s.offline_mode is False


@pytest.mark.parametrize("value", ["", "YOUR_GROQ_KEY", "# paste key here", "   "])
def test_placeholder_keys_count_as_missing(tmp_path, monkeypatch, value):
    assert _settings_from(tmp_path, monkeypatch, f"GROQ_API_KEY={value}\n").groq_api_key == ""


@pytest.mark.parametrize("template", [PROJECT / ".env.example", PROJECT.parent / ".env.example"])
def test_copied_env_template_has_no_keys_and_no_withdrawn_models(tmp_path, monkeypatch, template):
    if not template.exists():
        pytest.skip(f"{template} not present")
    s = _settings_from(tmp_path, monkeypatch, template.read_text(encoding="utf-8"))
    keys = [n for n in Settings.model_fields if n.endswith(("_api_key", "_api_user", "_api_secret"))]
    assert {n: getattr(s, n) for n in keys if getattr(s, n)} == {}
    models = [getattr(s, n) for n in Settings.model_fields if n.endswith("_model")]
    assert [m for m in models if pf.withdrawn_warning(m)] == []


def test_invalid_number_is_reported_by_name(tmp_path, monkeypatch):
    with pytest.raises(ValidationError, match="request_timeout_seconds"):
        _settings_from(tmp_path, monkeypatch, "REQUEST_TIMEOUT_SECONDS=soon\n")


# ── 2 and 3. Missing keys and invalid provider configuration ─────────


def test_every_default_model_has_a_known_provider():
    defaults = Settings(_env_file=None)
    models = {n: getattr(defaults, n) for n in Settings.model_fields if n.endswith("_model")}
    assert models and all(pf.provider_of(m) for m in models.values()), models
    assert [m for m in models.values() if pf.withdrawn_warning(m)] == []


def test_model_without_key_is_unusable_and_says_why(online):
    online(groq_api_key="")
    assert "no API key configured for groq" in pf.model_problem("groq/any")
    online(groq_api_key="k")
    assert pf.model_problem("groq/any") is None


@pytest.mark.parametrize("name", ["", "llama-3", "openai/gpt", "nvidia/nemotron"])
def test_unrecognised_model_names_are_rejected_not_called(online, name):
    online(groq_api_key="k")
    assert "unrecognised model name" in pf.model_problem(name)


def test_offline_mode_wins_over_keys(monkeypatch):
    monkeypatch.setattr(settings, "offline_mode", True)
    monkeypatch.setattr(settings, "groq_api_key", "k")
    monkeypatch.setattr(settings, "sightengine_api_user", "u")
    monkeypatch.setattr(settings, "sightengine_api_secret", "s")
    assert pf.model_problem("groq/any") == "OFFLINE_MODE is on"
    assert pf.sightengine_usable() is False
    assert pf.runtime_status()["mode"] == "offline"


def test_role_endpoint_not_reused_for_another_provider(online):
    """ROUTER_MODEL can move to NVIDIA without hitting the Groq endpoint."""
    online(groq_api_key="groq-key", router_model="nvidia_nim/nvidia/m",
           router_endpoint="https://api.groq.com/openai/v1")
    args = pf.get_router_model()._additional_args
    assert args["base_url"] == settings.primary_endpoint
    assert args["api_key"] != "groq-key"


def test_runtime_status_modes(online):
    assert pf.runtime_status()["mode"] == "offline"
    online(sightengine_api_user="u", sightengine_api_secret="s")
    status = pf.runtime_status()
    assert (status["mode"], status["detection_available"]) == ("degraded", True)


def test_language_model_alone_is_not_a_detector(online):
    online(groq_api_key="k")
    assert pf.runtime_status()["detection_available"] is False
