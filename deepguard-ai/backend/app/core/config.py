"""Pydantic Settings for DeepGuard AI — all runtime config driven by environment variables."""

import os
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# .env lives at project root (docker-compose auto-loads it).
# Path from this file: backend/app/core/config.py -> ../../../.env
_env_file = str(Path(__file__).resolve().parents[3] / ".env")

_CREDENTIAL_FIELDS = (
    "sightengine_api_user", "sightengine_api_secret", "google_api_key",
    "router_api_key", "router_fallback2_api_key", "router_fallback3_api_key",
    "primary_api_key", "fallback1_api_key",
    "report_fallback2_api_key", "report_fallback3_api_key",
    "groq_api_key", "tavily_api_key",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # A tool process gets no keys: tools/runner.py sets this variable for it.
        env_file=None if os.environ.get("DEEPGUARD_TOOL_PROCESS") else _env_file,
        env_file_encoding="utf-8",
        # Unknown names in .env (e.g. a removed provider) must not stop startup.
        extra="ignore",
    )

    # ── Offline mode: never call an external service ─────────────────────
    offline_mode: bool = False

    # ── Sightengine (Analysis Primary — REST API) ─────────────────────────
    sightengine_enabled: bool = False  # keys alone do not switch it on
    sightengine_api_user: str = ""
    sightengine_api_secret: str = ""
    sightengine_api_url: str = "https://api.sightengine.com/1.0/check.json"

    # ── Google / Gemini (Fallback for Router, Analysis, Report) ──────────
    google_api_key: str = ""

    # ── Router Agent — Primary (Groq) ──────────────────────────────────
    router_model: str = "groq/openai/gpt-oss-120b"
    router_api_key: str = ""
    router_endpoint: str = "https://api.groq.com/openai/v1"

    # ── Router Agent — Fallback 1 (Gemini) ─────────────────────────────
    router_fallback1_model: str = "gemini-3.5-flash-lite"

    # ── Router Agent — Fallback 2 (NVIDIA Omni) ────────────────────────
    router_fallback2_model: str = "nvidia_nim/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
    router_fallback2_api_key: str = ""
    router_fallback2_endpoint: str = "https://integrate.api.nvidia.com/v1"

    # ── Router Agent — Fallback 3 (NVIDIA Super VL) ────────────────────────
    router_fallback3_model: str = "nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b"
    router_fallback3_api_key: str = ""
    router_fallback3_endpoint: str = "https://integrate.api.nvidia.com/v1"

    # ── Analysis Agent — Fallback 1 (NVIDIA Nemotron Omni via LiteLlm) ──
    # Previously was Primary before Sightengine integration.
    primary_model: str = "nvidia_nim/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
    primary_api_key: str = ""
    primary_endpoint: str = "https://integrate.api.nvidia.com/v1"

    # ── Analysis Agent — Fallback 2 (NVIDIA Nemotron 3.5 Super VL via LiteLlm) ─
    fallback1_model: str = "nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b"
    fallback1_api_key: str = ""
    fallback1_endpoint: str = "https://integrate.api.nvidia.com/v1"

    # ── Analysis Agent — Fallback 3 (Gemini — only if ENABLE_GEMINI_FALLBACK) ─
    fallback2_model: str = "gemini-3.5-flash-lite"

    # ── Report Agent — Primary (Groq) ─────────────────────────────────────
    report_model: str = "groq/openai/gpt-oss-120b"

    # ── Report Agent — Fallback 1 (Gemini) ────────────────────────────────
    report_fallback1_model: str = "gemini-3.5-flash-lite"

    # ── Report Agent — Fallback 2 (NVIDIA Omni) ───────────────────────────
    report_fallback2_model: str = "nvidia_nim/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
    report_fallback2_api_key: str = ""
    report_fallback2_endpoint: str = "https://integrate.api.nvidia.com/v1"

    # ── Report Agent — Fallback 3 (NVIDIA Super VL) ───────────────────────────
    report_fallback3_model: str = "nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b"
    report_fallback3_api_key: str = ""
    report_fallback3_endpoint: str = "https://integrate.api.nvidia.com/v1"

    # ── Groq (required for Router & Report Agent) ────────────────────────
    groq_api_key: str = ""

    # ── Tavily (replaces Google Custom Search) ─────────────────────────────
    tavily_api_key: str = ""

    # ── Gemini Fallback toggle (default OFF — applies to Router, Analysis, Report) ──
    enable_gemini_fallback: bool = False

    # ── Retry & Timeout ──────────────────────────────────────────────────
    max_retries_primary: int = 2
    request_timeout_seconds: int = 240

    # ── Upload Limits ────────────────────────────────────────────────────
    max_file_size_mb: int = 100
    # A small file can expand to gigabytes when decoded. Measured peak memory of the
    # whole backend: 1.3 GB at 12 MP, 2.2 GB at 24 MP, 3.4 GB at 50 MP. 26 accepts
    # 24 MP phones and 26 MP cameras. 48 and 50 MP photos must be made smaller first.
    max_image_megapixels: int = 26
    allowed_mime_types: list[str] = [
        "image/jpeg", "image/png", "image/webp", "video/mp4",
    ]

    # ── Investigation cases (new system, not used by /api/analyze) ───────
    investigations_enabled: bool = True
    case_storage_dir: str = ""  # empty: backend/data/cases
    case_retention_days: int = Field(default=7, ge=1)
    max_video_seconds: int = 300
    # Limits of one investigation. First guesses, to be changed after timing them.
    investigation_tool_calls: int = Field(default=10, ge=1)
    investigation_planner_calls: int = Field(default=14, ge=1)
    investigation_seconds: int = Field(default=300, ge=1)
    investigation_tool_seconds: int = Field(default=30, ge=1)
    investigation_tool_memory_mb: int = Field(default=2048, ge=128)
    # Each worker, and the check of a new file, can need the memory above at the same time.
    investigation_workers: int = Field(default=1, ge=1, le=4)
    investigation_queue_size: int = Field(default=5, ge=1, le=100)

    # ── Preprocessing ────────────────────────────────────────────────────
    image_target_size: int = 384
    clahe_clip_limit: float = 2.0
    denoise_strength: int = 10
    ela_quality: int = 95
    video_max_frames: int = 30
    video_informative_frames: int = 10

    # ── CORS (production frontend domain, no wildcard) ───────────────────
    frontend_url: str = ""
    cors_origins: str = ""

    # ── Rate Limiting ────────────────────────────────────────────────────
    rate_limit_per_minute: int = 20

    # ── Security ─────────────────────────────────────────────────────────
    pii_redaction_enabled: bool = True
    injection_detection_enabled: bool = True

    # ── Supervisor Agent — Gemini (native ADK string, not LiteLlm) ─────────
    supervisor_model: str = "gemini-3.5-flash-lite"
    # Text-only fallback, used when the supervisor model is unavailable or fails.
    supervisor_fallback_model: str = "groq/openai/gpt-oss-120b"

    # ── Logging ──────────────────────────────────────────────────────────
    log_level: str = "INFO"

    @field_validator(*_CREDENTIAL_FIELDS)
    @classmethod
    def _blank_placeholders(cls, value: str) -> str:
        """Treat untouched template values as "not set".

        Without this, YOUR_GROQ_KEY (or an inline comment after an empty value)
        looks like a real key and the app calls providers that cannot succeed.
        """
        value = value.strip()
        if value.startswith("#") or value.upper().startswith("YOUR_"):
            return ""
        return value


settings = Settings()

# ── Startup credential audit ──────────────────────────────────────────
import logging as _logging
_logging.getLogger(__name__).info(
    "Sightengine credentials: %s (user_len=%d secret_len=%d)",
    "PRESENT" if settings.sightengine_api_user and settings.sightengine_api_secret else "MISSING",
    len(settings.sightengine_api_user) if settings.sightengine_api_user else 0,
    len(settings.sightengine_api_secret) if settings.sightengine_api_secret else 0,
)
