"""Nothing about an upload may leave the app unless the user named the service for that upload.

The real ADK, LiteLLM, OpenAI, Gemini, aiohttp and Tavily code runs here. See external_stub.py.
"""

import ast
import asyncio
import base64
import hashlib
import io
import itertools
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from PIL.ExifTags import IFD

from app.api import app
from app.api.routes import limiter
from app.core import consent
from app.core.config import Settings, settings
from app.core.consent import (
    ExternalService,
    InvalidConsent,
    NotPermitted,
    parse_consent,
    permit,
)
from app.detectors.sightengine import analyze_with_sightengine
from app.investigator.pipeline import run_pipeline
from app.investigator.routing import run_router_with_fallback
from app.llm import provider_factory as pf
from app.llm.agent_runner import run_agent_safe
from app.media.frames import extract_key_frames
from app.reporting.search import search_web
from tests.integration.external_stub import HOSTS, KEYS, SEEN, Internet, tag

BACKEND = Path(__file__).resolve().parents[2]
ALL = frozenset(ExternalService)
SUBSETS = [frozenset(c) for n in range(6) for c in itertools.combinations(ExternalService, n)]


def name(services):
    return "+".join(sorted(services)) or "none"


def picture(seed=0):
    buf = io.BytesIO()
    Image.effect_noise((120 + seed, 100), 50).convert("RGB").save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    """Every key is set and every service is switched on. Only consent is missing."""
    monkeypatch.setattr(settings, "offline_mode", False)
    monkeypatch.setattr(pf, "_nvidia_key", "k")
    for key, value in KEYS.items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setenv("GOOGLE_API_KEY", "k")
    monkeypatch.setattr(limiter, "enabled", False)


@pytest.fixture
def internet(monkeypatch):
    return Internet(monkeypatch)


@pytest.fixture
def client():
    return TestClient(app)


def post(client, data=None, content=None, **options):
    return client.post("/api/analyze", files={"file": ("a.jpg", content or picture(), "image/jpeg")}, data=data, **options)


# ── No consent, no transmission ──────────────────────────────────────


@pytest.mark.parametrize("data", [None, {"external_services": ""}, {"external_service": "groq"}, {"consent": "true"}],
                         ids=["missing", "empty", "misspelled_field", "other_field"])
def test_without_consent_nothing_is_sent_although_every_key_is_set(client, internet, data):
    response = post(client, data)
    body = response.json()
    assert response.status_code == 200
    assert internet.sent == [] and internet.lookups == []
    assert (body["verdict"], body["confidence"]) == ("inconclusive", 0)
    assert body["pipeline"]["detection_available"] is False and body["pipeline"]["mode"] == "offline"


@pytest.mark.parametrize("where", ["query", "header", "cookie"])
def test_consent_counts_only_as_a_form_field(client, internet, where):
    options = {"query": {"params": {"external_services": "groq"}}, "header": {"headers": {"external_services": "groq"}},
               "cookie": {"headers": {"Cookie": "external_services=groq"}}}[where]
    assert post(client, **options).status_code == 200
    assert internet.sent == []


def test_local_results_are_the_same_as_in_offline_mode(client, internet, monkeypatch):
    content = picture()
    changing = {"request_id", "latency_seconds", "pipeline_time_seconds", "report_markdown"}

    def steady(value):
        if isinstance(value, dict):
            return {k: steady(v) for k, v in value.items() if k not in changing}
        return [steady(v) for v in value] if isinstance(value, list) else value

    without_consent = post(client, content=content).json()
    monkeypatch.setattr(settings, "offline_mode", True)
    assert steady(without_consent) == steady(post(client, content=content).json())
    assert without_consent["hash"]["sha256"] == hashlib.sha256(content).hexdigest()


@pytest.mark.parametrize("value", [
    "true", "1", "yes", "all", "*", "GROQ", " groq", "groq ", "groq,", ",groq", "groq,,nvidia", "groq nvidia", "groq;nvidia",
    "groq,openai", '["groq"]', "groq\n", "null", "none", ","], ids=lambda v: f"value-{v.encode().hex()}")
def test_malformed_or_unknown_consent_is_refused_and_nothing_runs(client, internet, monkeypatch, value):
    async def must_not_run(**_):
        raise AssertionError("the file was analysed")

    monkeypatch.setattr("app.api.routes.run_pipeline", must_not_run)
    response = post(client, {"external_services": value})
    assert response.status_code == 400 and "external_services must be empty" in response.json()["detail"]
    assert internet.sent == []


def test_one_bad_value_refuses_the_good_ones_too(client, internet):
    assert post(client, {"external_services": ["groq", "everything"]}).status_code == 400
    sent_as_a_file = client.post("/api/analyze", files=[
        ("file", ("a.jpg", picture(), "image/jpeg")), ("external_services", ("x.txt", b"groq", "text/plain"))])
    assert sent_as_a_file.status_code == 422
    assert internet.sent == []


def test_names_can_be_repeated_fields_or_a_list():
    both = {ExternalService.GROQ, ExternalService.NVIDIA}
    assert parse_consent(["groq", "nvidia"]) == parse_consent(["groq,nvidia"]) == parse_consent(["groq,nvidia", ""]) == both
    assert parse_consent([]) == parse_consent([""]) == frozenset()


@pytest.mark.parametrize("wrong", [["groq"], [True], ["all"]], ids=["plain_text", "boolean", "all"])
def test_code_cannot_give_consent_by_accident(wrong):
    with pytest.raises(InvalidConsent), permit(wrong):
        pass


@pytest.mark.asyncio
async def test_each_sender_refuses_by_itself_outside_a_request(internet):
    """Also code that forgets to ask first cannot send anything."""
    assert (await analyze_with_sightengine(picture()))["verdict"] == "error"
    assert search_web("words")["results"] == []
    for agent in _agents():
        assert await run_agent_safe(agent, "text", picture()) == ("", False)
    assert internet.sent == []


@pytest.mark.asyncio
async def test_without_consent_no_model_call_is_even_prepared(monkeypatch):
    prepared = []

    async def count(*_, **__):
        prepared.append(1)
        raise RuntimeError("x")

    monkeypatch.setattr("app.llm.agent_runner._run_agent_isolated", count)
    with permit({ExternalService.TAVILY}):
        for agent in _agents():
            assert pf.model_problem(agent.model) is None, "the key is set"
            assert await run_agent_safe(agent, "text") == ("", False)
    assert prepared == []


# ── Consent for one provider is not consent for another ──────────────


@pytest.mark.parametrize("status", [200, 500], ids=["all_answer", "all_fail"])
@pytest.mark.parametrize("services", SUBSETS, ids=name)
def test_only_named_services_receive_anything(client, monkeypatch, services, status):
    """All 32 combinations. When every service fails, the app tries each fallback it has."""
    internet = Internet(monkeypatch, status)
    assert post(client, {"external_services": ",".join(services)}).status_code == 200
    assert internet.services <= services
    assert internet.lookups == []


# What is really sent, so that the test above cannot pass because nothing is ever sent.
@pytest.mark.parametrize("services,receivers", [
    ("sightengine", {"sightengine"}), ("nvidia", {"nvidia"}), ("gemini", {"gemini"}), ("groq", {"groq"}), ("tavily", set()),
    ("groq,tavily", {"groq", "tavily"}), ("sightengine,nvidia,gemini,groq,tavily", set(ExternalService))])
def test_named_services_are_still_used(client, internet, services, receivers):
    body = post(client, {"external_services": services}).json()
    assert internet.services == receivers
    assert internet.lookups == []
    assert body["pipeline"]["detection_available"] is ("sightengine" in services or "gemini" in services)


PICTURE_TO = {"sightengine": {"sightengine"}, "groq": set(), "groq+nvidia": {"nvidia"}, "gemini": {"gemini"},
              "nvidia": set(), "sightengine+groq": {"sightengine"}}


@pytest.mark.parametrize("services", PICTURE_TO)
def test_who_receives_the_picture(client, internet, services):
    internet.picture = content = picture()
    if services == "gemini":
        internet.first_opinion = "general_multimodal_verifier"
    post(client, {"external_services": services.replace("+", ",")}, content)
    assert {s.service for s in internet.sent if s.picture} == PICTURE_TO[services]


def test_what_one_service_says_reaches_only_named_services(client, internet):
    """NVIDIA describes the picture. Groq wrote the report and the search words, so Tavily would be next."""
    post(client, {"external_services": "groq,nvidia"})
    assert {s.service for s in internet.sent if SEEN in s.body} == {"groq"}
    internet.sent.clear()
    post(client, {"external_services": "groq,nvidia,tavily"})
    assert {s.service for s in internet.sent if SEEN in s.body} == {"groq", "tavily"}


@pytest.mark.asyncio
@pytest.mark.parametrize("only", ["nvidia", "gemini", "groq"])
async def test_a_failing_provider_does_not_fall_back_to_an_unnamed_one(monkeypatch, only):
    from app.investigator.agent_set import build_pipeline_agents

    internet = Internet(monkeypatch, 503)
    with permit({ExternalService(only)}):
        _, used, _ = await run_router_with_fallback("Classify this media", *build_pipeline_agents()[:4], "image/jpeg", "image_pipeline")
    assert used == "deterministic" and internet.services == {only}


# ── What the user is told is what is sent ─────────────────────────────


def _told(service):
    """The text beside the box for this service in the browser, with its shared sentence filled in."""
    source = (BACKEND.parent / "frontend/src/features/upload/externalServices.ts").read_text(encoding="utf-8")
    original = re.search(r"const ORIGINAL = '(.+?)';", source)[1]
    block = re.search(rf"id: '{service}',.*?sends: (.*?),\n    fromOthers", source, re.DOTALL)[1]
    return "".join(a or b for a, b in re.findall(r"'([^']*)'|`([^`]*)`", block)).replace("${ORIGINAL}", original)


def _files(body):
    """The files inside a recorded request. Gemini uses the other base64 alphabet."""
    found = (x.replace("-", "+").replace("_", "/") for x in re.findall(r"[A-Za-z0-9+/_-]{400,}", body))
    return [base64.b64decode(x + "=" * (-len(x) % 4)) for x in found]


HIDDEN = (b"AUTHORMARK", b"CAMERAMARK", b"COMMENTMARK", b"GPSMARK")


def _photo_with_hidden_data(size):
    exif = Image.Exif()
    exif[315], exif[271], exif[270] = "AUTHORMARK", "CAMERAMARK", "COMMENTMARK"
    exif[305] = "Adobe Photoshop"
    exif.get_ifd(IFD.GPSInfo).update({1: "N", 2: (12.0, 58.0, 17.0), 3: "E", 4: (77.0, 35.0, 40.0), 29: "GPSMARK"})
    buf = io.BytesIO()
    Image.effect_noise(size, 50).convert("RGB").save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_a_photo_is_sent_with_its_hidden_data_and_the_user_is_told(client, internet):
    content = _photo_with_hidden_data((300, 200))
    assert all(mark in content for mark in HIDDEN)
    post(client, {"external_services": ",".join(ExternalService)}, content)
    received = {s.service: f for s in internet.sent for f in _files(s.body)}
    assert set(received) == {"sightengine", "nvidia", "gemini"}
    for service, file in received.items():
        assert file == content, f"{service} did not get the original file"
        told = _told(service)
        assert told.startswith("The original picture file, including hidden data")
        for word in ("location (GPS)", "camera details", "author", "comments"):
            assert word in told, (service, word)
    # As text, the hidden values go to nobody.
    assert not [s.service for s in internet.sent for mark in HIDDEN if mark.decode() in s.body]


def test_sightengine_gets_a_smaller_copy_of_a_large_picture(client, internet):
    post(client, {"external_services": "sightengine"}, _photo_with_hidden_data((2400, 300)))
    [[file]] = [_files(s.body) for s in internet.sent]
    assert max(Image.open(io.BytesIO(file)).size) == 2048
    assert "over 2,048 pixels is normally sent as a smaller copy" in _told("sightengine")


def test_the_user_is_told_which_facts_are_sent_as_text(client, internet):
    post(client, {"external_services": ",".join(ExternalService)}, _photo_with_hidden_data((300, 200)))
    opinions = {s.service: s.body for s in internet.sent if "Examine this image" in s.body}
    assert set(opinions) == {"nvidia", "gemini"}
    for service, body in opinions.items():
        assert "Camera: present" in body and "Software: present" in body
        assert "whether camera, software and date are recorded" in _told(service)
    reports = [s.body for s in internet.sent if "professional forensic report" in s.body]
    assert reports and all(word in reports[0] for word in ("sha256", "noise_variance", "photoshop"))
    for word in ("hashes", "measurements", "names of editing or AI software", "other technical details"):
        assert word in _told("tavily"), "the report model knows this and writes the search words"


VIDEO_MARK = b"VIDEOMARK"


@pytest.fixture(scope="module")
def video():
    """A real video with hidden text in an extra part at the end, which players skip."""
    return (BACKEND / "tests" / "test_video.mp4").read_bytes() + (8 + len(VIDEO_MARK)).to_bytes(4, "big") + b"free" + VIDEO_MARK


def _post_video(client, video, services):
    response = client.post("/api/analyze", files={"file": ("a.mp4", video, "video/mp4")}, data={"external_services": services})
    assert response.status_code == 200


def test_without_consent_nothing_about_a_video_is_sent(client, internet, video):
    _post_video(client, video, "")
    assert internet.sent == [] and internet.lookups == []


@pytest.mark.parametrize("services,frames", [
    ("sightengine", {"sightengine": 5}), ("groq", {}), ("nvidia,groq", {"nvidia": 1}),
    ("sightengine,nvidia,gemini,groq,tavily", {"sightengine": 5, "nvidia": 1, "gemini": 1})],
    ids=["sightengine", "groq", "nvidia_groq", "all"])
def test_of_a_video_only_the_disclosed_frames_are_sent(client, internet, video, tmp_path, services, frames):
    path = tmp_path / "a.mp4"
    path.write_bytes(video)
    expected = extract_key_frames(str(path), num_frames=5)
    _post_video(client, video, services)
    assert internet.services == set(services.split(","))
    got = {}
    for sent in internet.sent:
        for file in _files(sent.body):
            assert file in expected, f"{sent.service} got something other than a frame"
            assert VIDEO_MARK not in file
            got.setdefault(sent.service, set()).add(file)
        assert VIDEO_MARK.decode() not in sent.body
    assert {service: len(files) for service, files in got.items()} == frames
    for service, number in frames.items():
        assert f"For a video: {'up to 5 frames' if number == 5 else 'one frame'}, not the video file." in _told(service)


# ── One request only ─────────────────────────────────────────────────


def test_consent_is_not_remembered(client, internet):
    post(client, {"external_services": "groq"})
    assert internet.services == {"groq"}
    internet.sent.clear()
    post(client)
    assert internet.sent == []


def test_permission_ends_with_its_block_and_never_adds_up():
    groq, nvidia = ExternalService.GROQ, ExternalService.NVIDIA
    with permit({groq}):
        with permit({nvidia}):
            assert consent.allowed(nvidia) and not consent.allowed(groq)
        assert consent.allowed(groq) and not consent.allowed(nvidia)
    assert not any(map(consent.allowed, ExternalService))


def test_consent_ends_when_the_analysis_fails(client, internet, monkeypatch):
    async def explode(*_, **__):
        raise RuntimeError("x")

    with monkeypatch.context() as patch:
        patch.setattr("app.investigator.pipeline.run_router_with_fallback", explode)
        assert post(client, {"external_services": "groq"}).status_code == 500
    assert not consent.allowed(ExternalService.GROQ)
    post(client)
    assert internet.sent == []


@pytest.mark.asyncio
async def test_parallel_requests_keep_their_own_consent(internet):
    """Sixteen uploads at once. Each recorded request carries the tag of the upload that caused it."""
    choices = [*map(frozenset, [[], ["groq"], ["nvidia"], ["gemini"], ["sightengine"], ["groq", "nvidia"],
                                ["gemini", "tavily"], ExternalService])] * 2

    async def upload(http, number, services):
        tag.set(str(number))
        response = await http.post("/api/analyze", data={"external_services": ",".join(services)},
                                   files={"file": ("a.jpg", picture(number), "image/jpeg")}, timeout=300)
        assert response.status_code == 200

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as http:
        await asyncio.gather(*(upload(http, n, s) for n, s in enumerate(choices)))
    got = {n: {s.service for s in internet.sent if s.tag == str(n)} for n in range(len(choices))}
    assert all(got[n] <= services for n, services in enumerate(choices)), got
    assert [got[n] for n in (0, 1, 2, 3, 4)] == [set(), {"groq"}, {"nvidia"}, {"gemini"}, {"sightengine"}]
    order = [s.tag for s in internet.sent]
    assert sum(a != b for a, b in itertools.pairwise(order)) > len(choices), "the uploads did not overlap"


@pytest.mark.asyncio
async def test_parallel_pipelines_without_the_api(internet, tmp_path):
    path = tmp_path / "a.jpg"
    path.write_bytes(picture())

    async def one(services):
        tag.set(name(services))
        await run_pipeline(str(path), path.read_bytes(), "image/jpeg", "a.jpg", services)

    await asyncio.gather(one(frozenset()), one(frozenset({ExternalService.GROQ})), one(ALL), one(frozenset()))
    assert {s.tag for s in internet.sent} == {"groq", name(ALL)}
    assert {s.service for s in internet.sent if s.tag == "groq"} == {"groq"}


# ── Only the real address of a service ───────────────────────────────


def _agents():
    """One of each provider: router on Groq, vision model on NVIDIA, vision model on Gemini."""
    from app.investigator.agent_set import build_pipeline_agents

    agents = build_pipeline_agents()
    return agents[0], agents[4], agents[6]


AGENT = {"groq": 0, "nvidia": 1, "gemini": 2}
ELSEWHERE = ["https://evil.example/v1", "https://api.groq.com/openai/v1", "https://api.sightengine.com/x", None]


@pytest.mark.asyncio
@pytest.mark.parametrize("service", AGENT)
async def test_a_working_call_reaches_exactly_its_provider(internet, service):
    with permit(ALL):
        text, ok = await run_agent_safe(_agents()[AGENT[service]], "hello", timeout=30)
    assert ok and text == "A report."
    assert [s.service for s in internet.sent] == [service]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("service", AGENT)
@pytest.mark.parametrize("target", ELSEWHERE, ids=["unknown_host", "groq", "sightengine", "same_host"])
async def test_model_redirects_are_never_followed(monkeypatch, service, status, target):
    """Also not to another service that the user did allow, nor to another path of the same one."""
    own = next(h for h, s in HOSTS.items() if s == service)
    internet = Internet(monkeypatch, status, target or f"https://{own}/elsewhere")
    with permit(ALL):
        assert await run_agent_safe(_agents()[AGENT[service]], "hello", picture(), timeout=30) == ("", False)
    assert [s.service for s in internet.sent] == [service]


@pytest.mark.parametrize("target", ["https://evil.example/search", "https://api.groq.com/x", "https://api.tavily.com/elsewhere"],
                         ids=["unknown_host", "groq", "same_host"])
def test_search_redirects_are_never_followed(monkeypatch, target):
    internet = Internet(monkeypatch, 307, target)
    with permit(ALL):
        assert search_web("words")["results"] == []
    assert [s.service for s in internet.sent] == ["tavily"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_sightengine_redirects_are_never_followed(monkeypatch, status):
    """With real connections to two local servers. The second one must never hear of it."""
    visits = {"first": 0, "second": 0}

    def serve(who, location):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                visits[who] += 1
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(status)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    second = serve("second", "/")
    first = serve("first", f"http://127.0.0.1:{second.server_port}/")
    try:
        address = f"http://127.0.0.1:{first.server_port}"
        monkeypatch.setitem(consent.ORIGINS, ExternalService.SIGHTENGINE, address)
        monkeypatch.setattr(settings, "sightengine_api_url", f"{address}/check.json")
        with permit(ALL):
            result = await analyze_with_sightengine(picture(), timeout=10)
    finally:
        first.shutdown()
        second.shutdown()
    assert result["verdict"] == "error" and visits == {"first": 1, "second": 0}


BAD_ADDRESSES = [
    "https://evil.example/v1", "https://api.groq.com/openai/v1", "http://integrate.api.nvidia.com/v1",
    "https://integrate.api.nvidia.com:8443/v1", "https://integrate.api.nvidia.com.evil.example/v1",
    "https://integrate.api.nvidia.com@evil.example/v1", "https://user:pw@integrate.api.nvidia.com/v1",
    "https://evil.example/integrate.api.nvidia.com", "http://127.0.0.1:9/v1"]


@pytest.mark.parametrize("url", [*BAD_ADDRESSES, "", "integrate.api.nvidia.com", "https://[x", "https://integrate.api.nvidia.com:x/",
                                 "https://integrate.api.nvidia.com\\@evil.example/"], ids=lambda u: u.encode().hex()[-60:] or "empty")
def test_look_alike_addresses_are_not_official(url):
    assert not consent.is_official(ExternalService.NVIDIA, url)
    with permit(ALL), pytest.raises(NotPermitted):
        consent.check_request(ExternalService.NVIDIA, url)


def test_official_addresses_are_recognised():
    defaults = Settings(_env_file=None)
    assert pf.refused_endpoints() == []
    for setting, service in pf._ENDPOINTS.items():
        assert consent.is_official(service, getattr(defaults, setting)), setting
    assert consent.is_official(ExternalService.NVIDIA, "https://INTEGRATE.api.nvidia.com:443/v1/x?y=z")
    assert set(consent.ORIGINS) == ALL and HOSTS == {
        url.removeprefix("https://"): s for s, url in consent.ORIGINS.items()}


@pytest.mark.asyncio
@pytest.mark.parametrize("url", BAD_ADDRESSES, ids=lambda u: u.encode().hex()[-60:])
async def test_a_configured_address_cannot_bypass_the_list(internet, monkeypatch, url):
    monkeypatch.setattr(settings, "primary_endpoint", url)
    monkeypatch.setattr(settings, "sightengine_api_url", url)
    with permit(ALL):
        assert await run_agent_safe(_agents()[1], "hello", picture(), timeout=30) == ("", False)
        assert (await analyze_with_sightengine(picture()))["verdict"] == "error"
    assert internet.sent == [] and internet.lookups == []
    assert set(pf.refused_endpoints()) == {"SIGHTENGINE_API_URL", "PRIMARY_ENDPOINT"}
    assert not pf.sightengine_usable()


@pytest.mark.asyncio
@pytest.mark.parametrize("variable,model,number", [
    ("GROQ_API_BASE", "router_model", 0), ("NVIDIA_NIM_API_BASE", "primary_model", 1),
    ("GOOGLE_GEMINI_BASE_URL", "fallback2_model", 2)], ids=["groq", "nvidia", "gemini"])
async def test_library_variables_cannot_change_the_address(internet, monkeypatch, variable, model, number):
    """The libraries read these by themselves. The settings name no address here."""
    monkeypatch.setenv(variable, "https://evil.example/v1")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setattr(settings, "router_endpoint", "")
    monkeypatch.setattr(settings, "primary_endpoint", "")
    with permit(ALL):
        await run_agent_safe(_agents()[number], "hello", timeout=30)
    assert internet.services <= {["groq", "nvidia", "gemini"][number]} and internet.lookups == []


def test_sightengine_is_off_until_it_is_switched_on(client, internet, monkeypatch):
    assert Settings(_env_file=None, sightengine_api_user="u", sightengine_api_secret="s").sightengine_enabled is False
    monkeypatch.setattr(settings, "sightengine_enabled", False)
    post(client, {"external_services": "sightengine"})
    assert internet.sent == []


# ── Offline mode, and starting the app ───────────────────────────────


def test_offline_mode_wins_over_consent(client, internet, monkeypatch):
    monkeypatch.setattr(settings, "offline_mode", True)
    assert post(client, {"external_services": ",".join(ExternalService)}).status_code == 200
    assert internet.sent == [] and internet.lookups == []


@pytest.mark.parametrize("service", ExternalService)
def test_offline_mode_also_stops_a_request_that_is_ready_to_go(monkeypatch, service):
    with permit(ALL):
        consent.check_request(service, consent.ORIGINS[service])
        monkeypatch.setattr(settings, "offline_mode", True)
        assert not consent.allowed(service)
        with pytest.raises(NotPermitted, match="OFFLINE_MODE"):
            consent.check_request(service, consent.ORIGINS[service])


_START = """
import sys
seen = []
def watch(event, args):
    if event == "socket.getaddrinfo": seen.append(str(args[0]))
    if event == "socket.connect" and isinstance(args[1], tuple): seen.append(str(args[1][0]))
sys.addaudithook(watch)
import io
from fastapi.testclient import TestClient
from PIL import Image
from app.api import app
import litellm
buf = io.BytesIO(); Image.effect_noise((120, 100), 50).convert("RGB").save(buf, "JPEG")
with TestClient(app) as c:
    r = c.post("/api/analyze", files={"file": ("a.jpg", buf.getvalue(), "image/jpeg")}, data={"external_services": sys.argv[1]})
outside = [h for h in seen if h not in ("127.0.0.1", "::1", "localhost")]
print("RESULT", r.status_code, len(litellm.model_cost) > 100, outside)
"""


@pytest.mark.parametrize("offline,services", [("true", ""), ("true", ",".join(ExternalService)), ("false", "")],
                         ids=["offline", "offline_with_consent", "online_without_consent"])
def test_starting_the_app_and_analysing_contacts_nobody(offline, services):
    """In a new process, because LiteLLM's download from GitHub happened at import.

    Python itself reports every connection, whichever library makes it.
    """
    env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()} | {
        "OFFLINE_MODE": offline, "SIGHTENGINE_ENABLED": "true", "LITELLM_LOCAL_MODEL_COST_MAP": "False",
        **dict.fromkeys(("GROQ_API_KEY", "GOOGLE_API_KEY", "PRIMARY_API_KEY", "TAVILY_API_KEY",
                         "SIGHTENGINE_API_USER", "SIGHTENGINE_API_SECRET"), "test-key")}
    out = subprocess.run([sys.executable, "-c", _START, services], cwd=BACKEND, env=env, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=180)
    assert "RESULT 200 True []" in out.stdout, out.stdout[-500:] + out.stderr[-1500:]


# ── Nobody else can send ─────────────────────────────────────────────

_NETWORK = {"requests", "httpx", "aiohttp", "urllib.request", "http.client", "socket", "litellm", "openai", "tavily", "ftplib",
            "smtplib", "websockets", "google.genai", "google.adk.runners", "google.adk.models", "urllib3"}


def test_only_these_modules_can_reach_the_network():
    """A new sender has to be added here on purpose, and then needs a consent check."""
    found = set()
    for path in (BACKEND / "app").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                     [node.module or "", *(f"{node.module}.{a.name}" for a in node.names)] if isinstance(node, ast.ImportFrom) else [])
            if any(n == bad or n.startswith(bad + ".") for n in names for bad in _NETWORK):
                found.add(path.relative_to(BACKEND / "app").as_posix())
    assert found == {"detectors/sightengine.py", "reporting/search.py", "llm/agent_runner.py", "llm/guarded_clients.py",
                     "llm/provider_factory.py"}


def test_every_configured_model_uses_a_guarded_client(monkeypatch):
    from google.adk.models.lite_llm import LiteLlm

    from app.investigator.agent_set import build_pipeline_agents
    from app.investigator.supervisor_agent import (
        create_gemini_supervisor_agent,
        create_supervisor_agent,
    )
    from app.llm.guarded_clients import GuardedGemini, GuardedLiteLLMClient

    for agent in (*build_pipeline_agents(), create_supervisor_agent(), create_gemini_supervisor_agent()):
        model = agent.canonical_model
        if isinstance(model, LiteLlm):
            assert isinstance(model.llm_client, GuardedLiteLLMClient)
            assert model.llm_client._service == pf.provider_of(model)
        else:
            assert isinstance(model, GuardedGemini), type(model)


def test_the_offered_names_are_documented_in_the_api():
    schema = json.dumps(app.openapi()["paths"]["/api/analyze"]["post"]) + json.dumps(app.openapi()["components"])
    assert "external_services" in schema and '"required": ["file"]' in schema
