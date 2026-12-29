"""Offline tests for configuration, provider availability and startup.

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
from PIL import Image
from pydantic import ValidationError

from app import runner
from app.agents import provider_factory as pf
from app.config import Settings, settings

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND.parent


@pytest.fixture
def jpg(tmp_path) -> Path:
    path = tmp_path / "sample.jpg"
    Image.effect_noise((200, 200), 40).convert("RGB").save(path, quality=90)
    return path


@pytest.fixture
def online(monkeypatch):
    """Allow provider calls in this test, with no keys until the test sets them."""
    monkeypatch.setattr(settings, "offline_mode", False)
    monkeypatch.setattr(pf, "_nvidia_key", "")
    return lambda **values: [monkeypatch.setattr(settings, k, v) for k, v in values.items()]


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


# ── 4. Provider unavailable or failing ───────────────────────────────


class _Agent:
    name = "stub"
    model = "groq/any"


@pytest.mark.asyncio
async def test_unusable_provider_is_skipped_without_a_call(monkeypatch):
    async def must_not_run(*args, **kwargs):
        raise AssertionError("provider was called")

    monkeypatch.setattr(runner, "_run_agent_isolated", must_not_run)
    assert await runner._run_agent_safe(_Agent(), "hi") == ("", False)


@pytest.mark.asyncio
async def test_hanging_provider_times_out(monkeypatch, online):
    online(groq_api_key="k")

    async def hang(*args, **kwargs):
        await asyncio.sleep(30)

    monkeypatch.setattr(runner, "_run_agent_isolated", hang)
    started = time.perf_counter()
    assert await runner._run_agent_safe(_Agent(), "hi", timeout=0.1) == ("", False)
    assert time.perf_counter() - started < 5


@pytest.mark.asyncio
async def test_provider_error_is_contained(monkeypatch, online):
    online(groq_api_key="k")

    async def gone(*args, **kwargs):
        raise RuntimeError("HTTP 410 Gone: model reached end of life")

    monkeypatch.setattr(runner, "_run_agent_isolated", gone)
    assert await runner._run_agent_safe(_Agent(), "hi") == ("", False)


@pytest.mark.asyncio
async def test_supervisor_uses_fallback_when_primary_fails(monkeypatch, online):
    online(groq_api_key="k", google_api_key="k")
    seen = []

    async def fake(agent, *args, **kwargs):
        seen.append(agent.name)
        return ("", False) if agent.name.endswith("gemini") else ('{"action":"CONCLUDE"}', True)

    monkeypatch.setattr(runner, "_run_agent_safe", fake)
    agents = [runner.create_gemini_supervisor_agent(), runner.create_supervisor_agent()]
    text, ok, model = await runner._run_supervisor_with_fallback("ctx", agents, 5, 0)
    assert ok and "CONCLUDE" in text and model == settings.supervisor_fallback_model
    assert seen == ["supervisor_agent_gemini", "supervisor_agent"]


@pytest.mark.asyncio
async def test_offline_pipeline_reports_no_result_rather_than_a_verdict(jpg):
    result = await runner.run_pipeline(str(jpg), jpg.read_bytes(), "image/jpeg", jpg.name)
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
    from app.providers import sightengine

    async def down(*args, **kwargs):
        return {"verdict": "error", "confidence": 0.0, "error": "quota"}

    monkeypatch.setattr(sightengine, "analyze_with_sightengine", down)
    result = await runner.run_pipeline(str(jpg), jpg.read_bytes(), "image/jpeg", jpg.name)
    assert result["report_json"]["verdict"] == "inconclusive"
    assert result["report_json"]["model_used"] == "none"


@pytest.mark.asyncio
async def test_all_providers_failing_is_not_presented_as_an_investigation(monkeypatch, online, jpg):
    """Every key is set, but nothing answers."""
    online(groq_api_key="k", google_api_key="k", primary_api_key="k",
           sightengine_api_user="u", sightengine_api_secret="s")
    from app.providers import sightengine

    async def down(*args, **kwargs):
        return {"verdict": "error", "confidence": 0.0, "error": "down"}

    async def gone(*args, **kwargs):
        raise RuntimeError("HTTP 503")

    monkeypatch.setattr(sightengine, "analyze_with_sightengine", down)
    monkeypatch.setattr(runner, "_run_agent_isolated", gone)
    result = await runner.run_pipeline(str(jpg), jpg.read_bytes(), "image/jpeg", jpg.name)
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
async def test_adk_and_litellm_versions_work_together(online, status, expected_ok):
    """The real ADK + LiteLLM code path, against a local HTTP stub (not a real provider)."""
    from app.agents.router_agent import create_router_agent

    server, received = _serve(status, {"role": "assistant", "content": '{"file_type":"image"}'})
    try:
        online(groq_api_key="test-key", router_endpoint=f"http://127.0.0.1:{server.server_port}/v1")
        text, ok = await runner._run_agent_safe(create_router_agent(), "classify", timeout=30)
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
