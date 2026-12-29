"""Shared test setup: tests run offline and never spend API quota.

The app reads deepguard-ai/.env, so without this file a developer's real keys
would be used by the pipeline tests. Environment variables override .env, so
blanking them here is enough. This must run before `app` is imported.

To use real keys on purpose: set RUN_LIVE_TESTS=1.
"""

import os

import pytest

LIVE = os.environ.get("RUN_LIVE_TESTS") == "1"

if not LIVE:
    os.environ["OFFLINE_MODE"] = "true"
    for _name in (
        "SIGHTENGINE_API_USER", "SIGHTENGINE_API_SECRET", "GOOGLE_API_KEY",
        "GROQ_API_KEY", "ROUTER_API_KEY", "TAVILY_API_KEY", "NVIDIA_NIM_API_KEY",
        "PRIMARY_API_KEY", "FALLBACK1_API_KEY",
        "ROUTER_FALLBACK2_API_KEY", "ROUTER_FALLBACK3_API_KEY",
        "REPORT_FALLBACK2_API_KEY", "REPORT_FALLBACK3_API_KEY",
    ):
        os.environ[_name] = ""

# Manual API experiments, not tests: no assertions, and they open fixed D:/ paths
# when imported, which breaks collection on any other machine.
collect_ignore = [
    "test_11b_final.py",
    "test_adk_format.py",
    "test_nim_response.py",
    "test_real_image.py",
    "test_response_format_real.py",
    "test_system_vs_user.py",
    "test_user_instruction.py",
]


@pytest.fixture(autouse=True)
def _isolated_audit_log(tmp_path, monkeypatch):
    """Keep test runs out of the real audit log."""
    from app.services import audit_service

    monkeypatch.setattr(audit_service, "_log_dir", lambda: tmp_path)
