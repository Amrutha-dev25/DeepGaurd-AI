"""Providers that are missing or failing, and application startup.

Providers here are absent, stubbed, or a local HTTP server. Passing tests show
that the app handles these situations, NOT that any real provider works.
"""

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import consent
from app.core.config import Settings, settings
from app.core.consent import ExternalService
from app.investigator import analysis
from app.investigator.pipeline import run_pipeline
from app.investigator.supervisor_agent import (
    create_gemini_supervisor_agent,
    create_supervisor_agent,
)
from app.llm import agent_runner
from tests.conftest import PRIVATE_SETTINGS

BACKEND = Path(__file__).resolve().parents[2]


# ── 4. Provider unavailable or failing ───────────────────────────────


class _Agent:
    name = "stub"
    model = "groq/any"


@pytest.mark.asyncio
async def test_unusable_provider_is_skipped_without_a_call(monkeypatch):
    async def must_not_run(*args, **kwargs):
        raise AssertionError("provider was called")

    monkeypatch.setattr(agent_runner, "_run_agent_isolated", must_not_run)
    assert await agent_runner.run_agent_safe(_Agent(), "hi") == ("", False)


@pytest.mark.asyncio
async def test_hanging_provider_times_out(monkeypatch, online):
    online(groq_api_key="k")

    async def hang(*args, **kwargs):
        await asyncio.sleep(30)

    monkeypatch.setattr(agent_runner, "_run_agent_isolated", hang)
    started = time.perf_counter()
    assert await agent_runner.run_agent_safe(_Agent(), "hi", timeout=0.1) == ("", False)
    assert time.perf_counter() - started < 5


@pytest.mark.asyncio
async def test_provider_error_is_contained(monkeypatch, online):
    online(groq_api_key="k")

    async def gone(*args, **kwargs):
        raise RuntimeError("HTTP 410 Gone: model reached end of life")

    monkeypatch.setattr(agent_runner, "_run_agent_isolated", gone)
    assert await agent_runner.run_agent_safe(_Agent(), "hi") == ("", False)


@pytest.mark.asyncio
async def test_supervisor_uses_fallback_when_primary_fails(monkeypatch, online):
    online(groq_api_key="k", google_api_key="k")
    seen = []

    async def fake(agent, *args, **kwargs):
        seen.append(agent.name)
        return ("", False) if agent.name.endswith("gemini") else ('{"action":"CONCLUDE"}', True)

    monkeypatch.setattr(analysis, "run_agent_safe", fake)
    agents = [create_gemini_supervisor_agent(), create_supervisor_agent()]
    text, ok, model = await analysis._run_supervisor_with_fallback("ctx", agents, 5, 0)
    assert ok and "CONCLUDE" in text and model == settings.supervisor_fallback_model
    assert seen == ["supervisor_agent_gemini", "supervisor_agent"]


@pytest.mark.asyncio
async def test_offline_pipeline_reports_no_result_rather_than_a_verdict(jpg):
    result = await run_pipeline(str(jpg), jpg.read_bytes(), "image/jpeg", jpg.name)
    report = result["report_json"]
    assert report["verdict"] == "inconclusive"
    assert report["confidence"] == 0.0
    assert report["model_used"] == "none"
    assert "No authenticity analysis was performed" in report["analysis_summary"]
    assert result["runtime"]["detection_available"] is False
    assert result["forensic_context"]["hash"]["sha256"]


@pytest.mark.asyncio
async def test_failed_detector_is_not_reported_as_a_verdict(monkeypatch, online, jpg):
    """Sightengine is configured but down, and nothing else is available."""
    online(sightengine_api_user="u", sightengine_api_secret="s")
    from app.detectors import sightengine

    async def down(*args, **kwargs):
        return {"verdict": "error", "confidence": 0.0, "error": "quota"}

    monkeypatch.setattr(sightengine, "analyze_with_sightengine", down)
    result = await run_pipeline(str(jpg), jpg.read_bytes(), "image/jpeg", jpg.name, frozenset(ExternalService))
    assert result["report_json"]["verdict"] == "inconclusive"
    assert result["report_json"]["model_used"] == "none"


@pytest.mark.asyncio
async def test_all_providers_failing_is_not_presented_as_an_investigation(monkeypatch, online, jpg):
    """Every key is set, but nothing answers."""
    online(groq_api_key="k", google_api_key="k", primary_api_key="k",
           sightengine_api_user="u", sightengine_api_secret="s")
    from app.detectors import sightengine

    async def down(*args, **kwargs):
        return {"verdict": "error", "confidence": 0.0, "error": "down"}

    async def gone(*args, **kwargs):
        raise RuntimeError("HTTP 503")

    monkeypatch.setattr(sightengine, "analyze_with_sightengine", down)
    monkeypatch.setattr(agent_runner, "_run_agent_isolated", gone)
    result = await run_pipeline(str(jpg), jpg.read_bytes(), "image/jpeg", jpg.name, frozenset(ExternalService))
    report = result["report_json"]
    assert (report["verdict"], report["confidence"]) == ("inconclusive", 0.0)
    assert "supervisor determined" not in json.dumps(report)


def _serve(status: int, message: dict):
    """Local OpenAI-compatible endpoint. Returns (server, received request bodies)."""
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body = json.dumps(
                {"id": "x", "object": "chat.completion", "created": 1, "model": "stub", "service_tier": "on_demand",
                 "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
                 "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
                if status == 200 else {"error": {"message": "model reached end of life"}}
            ).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, received


@pytest.mark.asyncio
@pytest.mark.parametrize("status,expected_ok", [(200, True), (410, False)])
async def test_adk_and_litellm_versions_work_together(online, monkeypatch, status, expected_ok):
    """The real ADK + LiteLLM code path, against a local HTTP stub (not a real provider)."""
    from app.investigator.router_agent import create_router_agent

    server, received = _serve(status, {"role": "assistant", "content": '{"file_type":"image"}'})
    try:
        # Only a test can do this: the address of a service is not a setting.
        monkeypatch.setitem(consent.ORIGINS, ExternalService.GROQ, f"http://127.0.0.1:{server.server_port}")
        online(groq_api_key="test-key", router_endpoint=f"http://127.0.0.1:{server.server_port}/v1")
        text, ok = await agent_runner.run_agent_safe(create_router_agent(), "classify", timeout=30)
    finally:
        server.shutdown()
    assert ok is expected_ok
    assert received and received[0]["model"] == settings.router_model.removeprefix("groq/")
    assert {t["function"]["name"] for t in received[0]["tools"]} == {"validate_upload", "detect_faces"}
    if expected_ok:
        assert "image" in text


# ── 5. Backend startup and routes ────────────────────────────────────


def test_fresh_process_starts_without_any_keys():
    env = {k: v for k, v in os.environ.items() if k.lower() not in Settings.model_fields}
    env |= {n.upper(): "" for n in Settings.model_fields if n.endswith(("_api_key", "_api_user", "_api_secret"))}
    env |= {n: os.environ[n] for n in PRIVATE_SETTINGS}  # "fresh" must not mean the developer's own cases and logs
    out = subprocess.run(
        [sys.executable, "-c",
         "from fastapi.testclient import TestClient\nfrom app.api import app\n"
         "with TestClient(app) as c: print('READY', c.get('/health/ready').json()['mode'])"],
        cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120,
    )
    assert "READY offline" in out.stdout, out.stderr[-2000:]


@pytest.fixture
def client():
    from app.api import app

    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("path,status", [("/health", "ok"), ("/livez", "ok"),
                                         ("/health/ready", "ready"), ("/readyz", "ready")])
def test_health_routes(client, path, status):
    response = client.get(path)
    assert response.status_code == 200 and response.json()["status"] == status


def test_readiness_never_contains_key_values(client, online):
    online(groq_api_key="SECRET-VALUE")
    assert "SECRET-VALUE" not in client.get("/health/ready").text


def test_analyze_route_offline(client, jpg):
    response = client.post("/api/analyze", files={"file": ("a.jpg", jpg.read_bytes(), "image/jpeg")})
    body = response.json()
    assert response.status_code == 200
    assert body["verdict"] == "inconclusive" and body["confidence"] == 0
    assert body["pipeline"]["mode"] == "offline"
    assert body["pipeline"]["detection_available"] is False
    assert body["report_text"] and body["diagnostic_images"]


def test_analyze_rejects_executable(client):
    response = client.post("/api/analyze", files={"file": ("a.exe", b"MZ\x90\x00", "application/x-msdownload")})
    assert response.status_code == 400


def test_frontend_origin_is_allowed(client):
    response = client.options("/api/analyze", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
