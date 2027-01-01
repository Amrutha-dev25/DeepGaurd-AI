"""Centralized provider factory: the single place that knows providers, keys and models.

Model strings are configured in app/core/config.py (environment-driven). The prefix
decides the provider, and therefore which key is used:
  - groq/...        Groq        (GROQ_API_KEY)
  - nvidia_nim/...  NVIDIA NIM  (PRIMARY_API_KEY or a role-specific key)
  - gemini-...      Gemini      (GOOGLE_API_KEY), native ADK string, not LiteLlm

This module also answers "can this model be called at all?" so that providers
without a key are skipped instead of being called and failing.
"""

import logging
import os
from collections.abc import Callable
from typing import Any

from google.adk.models.lite_llm import LiteLlm

from app.core.config import settings
from app.core.consent import ExternalService, allowed, is_official
from app.llm.guarded_clients import GuardedLiteLLMClient

logger = logging.getLogger(__name__)

# ── Key bootstrap ────────────────────────────────────────────────────
# LiteLLM's nvidia_nim provider and ADK's native Gemini client read their key
# from os.environ, while pydantic-settings only loads .env into `settings`.
# Copy the keys across explicitly so this does not depend on another library
# happening to load .env as a side effect.
_NVIDIA_KEY_SOURCES = [
    settings.primary_api_key,
    settings.fallback1_api_key,
    settings.router_fallback2_api_key,
    settings.router_fallback3_api_key,
    settings.report_fallback2_api_key,
    settings.report_fallback3_api_key,
]
_nvidia_key = next((k for k in _NVIDIA_KEY_SOURCES if k), "")
for _env_name, _value in (
    ("NVIDIA_NIM_API_KEY", _nvidia_key),
    ("GOOGLE_API_KEY", settings.google_api_key),
):
    if _value and not os.environ.get(_env_name):
        os.environ[_env_name] = _value

# Models known to be withdrawn, checked against provider pages on 2026-12-29.
# Used only to print a clear warning: an old .env overrides the defaults.
_WITHDRAWN_MODELS = {
    "llama-3.3-70b-versatile": "shut down by Groq on 2026-08-16 (free and developer tiers)",
    "nemotron-nano-12b-v2-vl": "marked deprecated by NVIDIA for its hosted endpoint",
    "gemini-2.5-flash": "limited by Google to accounts that already used it",
}


# ── Provider availability ────────────────────────────────────────────


def provider_of(model: Any) -> str | None:
    """Return 'groq', 'nvidia' or 'gemini' for a model string or LiteLlm, else None."""
    name = model if isinstance(model, str) else str(getattr(model, "model", "") or "")
    if name.startswith("groq/"):
        return "groq"
    if name.startswith("nvidia_nim/"):
        return "nvidia"
    if name.startswith("gemini-"):
        return "gemini"
    return None


def _key_for(provider: str | None) -> str:
    if provider == "groq":
        return settings.groq_api_key
    if provider == "nvidia":
        return _nvidia_key or os.environ.get("NVIDIA_NIM_API_KEY", "")
    if provider == "gemini":
        return settings.google_api_key or os.environ.get("GOOGLE_API_KEY", "")
    return ""


def model_problem(model: Any) -> str | None:
    """Explain why a model cannot be called, or return None if it can be tried.

    None means "configured", not "verified working": no network call is made.
    """
    if settings.offline_mode:
        return "OFFLINE_MODE is on"
    provider = provider_of(model)
    if provider is None:
        return "unrecognised model name (expected groq/..., nvidia_nim/... or gemini-...)"
    if not _key_for(provider):
        return f"no API key configured for {provider}"
    return None


def model_usable(model: Any) -> bool:
    return model_problem(model) is None


def send_problem(model: Any) -> str | None:
    """Like model_problem(), but for the current request: the user must have allowed this provider."""
    if problem := model_problem(model):
        return problem
    service = ExternalService(provider_of(model))
    return None if allowed(service) else f"the user has not allowed {service} for this request"


def model_permitted(model: Any) -> bool:
    return send_problem(model) is None


def withdrawn_warning(model: str) -> str | None:
    for name, reason in _WITHDRAWN_MODELS.items():
        if model.split("/")[-1] == name:
            return reason
    return None


def sightengine_usable() -> bool:
    return bool(
        not settings.offline_mode
        and settings.sightengine_enabled
        and settings.sightengine_api_user
        and settings.sightengine_api_secret
        and is_official(ExternalService.SIGHTENGINE, settings.sightengine_api_url)
    )


def sightengine_permitted() -> bool:
    return sightengine_usable() and allowed(ExternalService.SIGHTENGINE)


_ENDPOINTS = {
    "sightengine_api_url": ExternalService.SIGHTENGINE,
    "router_endpoint": ExternalService.GROQ,
    "router_fallback2_endpoint": ExternalService.NVIDIA,
    "router_fallback3_endpoint": ExternalService.NVIDIA,
    "primary_endpoint": ExternalService.NVIDIA,
    "fallback1_endpoint": ExternalService.NVIDIA,
    "report_fallback2_endpoint": ExternalService.NVIDIA,
    "report_fallback3_endpoint": ExternalService.NVIDIA,
}


def refused_endpoints() -> list[str]:
    """Settings that name another address than the service's own. Requests there are refused."""
    return [name.upper() for name, service in _ENDPOINTS.items()
            if getattr(settings, name) and not is_official(service, getattr(settings, name))]


def _gemini_fallback(model: str) -> list[str]:
    return [model] if settings.enable_gemini_fallback else []


def stage_models() -> dict[str, list[str]]:
    """Configured models per stage, in the order they are tried."""
    return {
        "router": [settings.router_model, settings.router_fallback2_model,
                   *_gemini_fallback(settings.router_fallback1_model)],
        "supervisor": [settings.supervisor_model, settings.supervisor_fallback_model],
        "analysis": [settings.primary_model, settings.fallback1_model, settings.fallback2_model],
        "report": [settings.report_model, settings.report_fallback2_model,
                   *_gemini_fallback(settings.report_fallback1_model)],
    }


def vision_fallback_usable(usable: Callable[[Any], bool] = model_usable) -> bool:
    """Vision LLMs only run when a supervisor can dispatch them."""
    stages = stage_models()
    return any(map(usable, stages["supervisor"])) and any(map(usable, stages["analysis"]))


def runtime_status(this_request: bool = False) -> dict[str, Any]:
    """Non-secret summary of what this process is configured to do.

    With `this_request`, only what the user has allowed for the current request counts.
    """
    usable = model_permitted if this_request else model_usable
    stages = {
        stage: any(usable(m) for m in models)
        for stage, models in stage_models().items()
    }
    detector = sightengine_permitted() if this_request else sightengine_usable()
    detection = detector or vision_fallback_usable(usable)
    if not detector and not any(stages.values()):
        mode = "offline"
    elif detector and all(stages.values()):
        mode = "full"
    else:
        mode = "degraded"
    return {
        "mode": mode,
        "detection_available": detection,
        "providers_configured": {"sightengine": detector, **stages},
    }


# ── Model construction ───────────────────────────────────────────────


def build_model(
    model: str,
    *,
    temperature: float,
    max_tokens: int,
    api_key: str = "",
    endpoint: str = "",
    endpoint_provider: str = "",
    json_output: bool = False,
) -> LiteLlm | str:
    """Build a model for any supported provider.

    `api_key` and `endpoint` are role-specific overrides. They apply only when
    the model belongs to `endpoint_provider`, so changing e.g. ROUTER_MODEL to an
    NVIDIA model does not send an NVIDIA request to the Groq endpoint.
    """
    provider = provider_of(model)
    if provider == "gemini":
        return model
    if provider != endpoint_provider:
        api_key = ""
        endpoint = settings.primary_endpoint if provider == "nvidia" else ""
    kwargs: dict[str, Any] = {
        "model": model,
        "api_key": api_key or _key_for(provider),
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if endpoint:
        kwargs["base_url"] = endpoint
    if json_output:
        kwargs["response_format"] = {"type": "json_object"}
    return LiteLlm(llm_client=GuardedLiteLLMClient(ExternalService(provider)), **kwargs)


# ── Router Agent ─────────────────────────────────────────────────────


def get_router_model() -> LiteLlm | str:
    """Router primary (default: Groq)."""
    return build_model(
        settings.router_model, temperature=0.1, max_tokens=1024,
        api_key=settings.groq_api_key,
        endpoint=settings.router_endpoint, endpoint_provider="groq",
    )


def get_router_fallback1_model() -> LiteLlm | str:
    """Router FB1 (default: NVIDIA Omni)."""
    return build_model(
        settings.router_fallback2_model, temperature=0.1, max_tokens=1024,
        api_key=settings.router_fallback2_api_key,
        endpoint=settings.router_fallback2_endpoint, endpoint_provider="nvidia",
    )


def get_router_fallback2_model() -> LiteLlm | str:
    """Router FB2 (default: NVIDIA Super VL). Built but not currently tried by the runner."""
    return build_model(
        settings.router_fallback3_model, temperature=0.1, max_tokens=1024,
        api_key=settings.router_fallback3_api_key,
        endpoint=settings.router_fallback3_endpoint, endpoint_provider="nvidia",
    )


def get_router_fallback3_model() -> LiteLlm | str:
    """Router FB3 (default: Gemini)."""
    return build_model(settings.router_fallback1_model, temperature=0.1, max_tokens=1024)


# ── Supervisor Agent ─────────────────────────────────────────────────


def get_supervisor_model() -> LiteLlm | str:
    """Supervisor primary (default: Gemini)."""
    return build_model(settings.supervisor_model, temperature=0.1, max_tokens=1024)


def get_supervisor_fallback_model() -> LiteLlm | str:
    """Supervisor fallback, text only (default: Groq)."""
    return build_model(settings.supervisor_fallback_model, temperature=0.1, max_tokens=1024)


# ── Analysis Agent ───────────────────────────────────────────────────


def get_analysis_primary_model() -> LiteLlm | str:
    """Analysis Agent (default: NVIDIA Omni) with JSON output."""
    return build_model(
        settings.primary_model, temperature=0.1, max_tokens=1024,
        api_key=settings.primary_api_key,
        endpoint=settings.primary_endpoint, endpoint_provider="nvidia", json_output=True,
    )


def get_analysis_fallback1_model() -> LiteLlm | str:
    """Analysis FB1 (default: NVIDIA Super VL) with JSON output."""
    return build_model(
        settings.fallback1_model, temperature=0.1, max_tokens=1024,
        api_key=settings.fallback1_api_key,
        endpoint=settings.fallback1_endpoint, endpoint_provider="nvidia", json_output=True,
    )


def get_analysis_fallback2_model() -> LiteLlm | str:
    """Analysis FB2 (default: Gemini)."""
    return build_model(settings.fallback2_model, temperature=0.1, max_tokens=1024, json_output=True)


# ── Report Agent ─────────────────────────────────────────────────────


def get_report_model() -> LiteLlm | str:
    """Report primary (default: Groq)."""
    return build_model(settings.report_model, temperature=0.2, max_tokens=2048)


def get_report_fallback1_model() -> LiteLlm | str:
    """Report FB1 (default: NVIDIA Omni)."""
    return build_model(
        settings.report_fallback2_model, temperature=0.2, max_tokens=2048,
        api_key=settings.report_fallback2_api_key,
        endpoint=settings.report_fallback2_endpoint, endpoint_provider="nvidia",
    )


def get_report_fallback2_model() -> LiteLlm | str:
    """Report FB2 (default: NVIDIA Super VL). Built but not currently tried by the runner."""
    return build_model(
        settings.report_fallback3_model, temperature=0.2, max_tokens=2048,
        api_key=settings.report_fallback3_api_key,
        endpoint=settings.report_fallback3_endpoint, endpoint_provider="nvidia",
    )


def get_report_fallback3_model() -> LiteLlm | str:
    """Report FB3 (default: Gemini)."""
    return build_model(settings.report_fallback1_model, temperature=0.2, max_tokens=2048)
