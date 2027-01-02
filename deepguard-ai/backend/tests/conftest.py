"""Shared test setup: tests run offline and never spend API quota.

The app reads deepguard-ai/.env, so without this file a developer's real keys
would be used by the pipeline tests. Environment variables override .env, so
blanking them here is enough. This must run before `app` is imported.

To use real keys on purpose: set RUN_LIVE_TESTS=1.
"""

import os
from contextvars import ContextVar
from pathlib import Path

import pytest
from PIL import Image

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


# Many tests start the app. They must not open, continue or delete the developer's own cases.
# test_investigation_api.py switches the service on, with a folder of its own.
os.environ["INVESTIGATIONS_ENABLED"] = "false"

LONGEST_TEST_NAME = 250


def pytest_collection_modifyitems(items):
    """Stop on every system if a test name is too long.

    pytest copies the name into an environment variable, and Windows allows only 32,767
    characters there. Large or binary parameters get into the name unless they have an ID.
    """
    long = sorted({item.nodeid.split("[")[0] for item in items if len(item.nodeid) > LONGEST_TEST_NAME})
    if long:
        raise pytest.UsageError(
            f"Test names over {LONGEST_TEST_NAME} characters. Use pytest.param(..., id='short name') in: {', '.join(long)}")


@pytest.fixture(autouse=True)
def _isolated_audit_log(tmp_path, monkeypatch):
    """Keep test runs out of the real audit log."""
    from app.reporting import audit_service

    monkeypatch.setattr(audit_service, "_log_dir", lambda: tmp_path)


@pytest.fixture
def jpg(tmp_path) -> Path:
    path = tmp_path / "sample.jpg"
    Image.effect_noise((200, 200), 40).convert("RGB").save(path, quality=90)
    return path


@pytest.fixture
def online(monkeypatch):
    """Allow provider calls in this test, with no keys until the test sets them.

    Calls outside a request have the user's consent for every service. run_pipeline() and the
    API take consent for themselves, so tests that use those have to name the services.
    """
    from app.core import consent
    from app.core.config import settings
    from app.llm import provider_factory as pf

    monkeypatch.setattr(settings, "offline_mode", False)
    monkeypatch.setattr(settings, "sightengine_enabled", True)
    monkeypatch.setattr(pf, "_nvidia_key", "")
    everyone = ContextVar("external_services", default=frozenset(consent.ExternalService))
    monkeypatch.setattr(consent, "_permitted", everyone)
    return lambda **values: [monkeypatch.setattr(settings, k, v) for k, v in values.items()]
