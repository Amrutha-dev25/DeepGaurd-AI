"""The investigation API: who may use it, what it answers, and that it tells nothing private.

The app runs with its real middleware, service, storage, loop and validator. Only the isolated
tool process is replaced, except in the last test, which uses a real server and real tools.
"""

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import app, investigations, local_only
from app.api.local_only import LocalOnly, local_origins, problem
from app.api.routes import limiter
from app.core.config import settings
from app.investigation import service as service_module
from app.investigation.intake import NOT_CHECKED, IntakeError
from app.investigation.report import CaseReport, EvidenceRecord, ObjectiveReport
from app.investigation.storage import CaseStore
from tests.contract.workspace import BACKEND
from tests.integration.loop_cases import FakeTools, photo
from tests.integration.test_service import WAIT, Gate, until
from tests.media_samples import SOFTWARE
from tests.unit.claim_cases import EDITOR

URL = "/api/v1/investigations"
CHANGE = {"X-DeepGuard-Request": "1"}
PAGE = "http://localhost:3000"
EVIL = "https://evil.example"
DATA = photo()
UNKNOWN = "case-" + "0" * 32
ROUTES = [(m, r.path.replace("{case_id}", UNKNOWN)) for r in investigations.router.routes for m in r.methods]


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "cases"


@pytest.fixture
def switched_on(monkeypatch, folder):
    monkeypatch.setattr(settings, "investigations_enabled", True)
    monkeypatch.setattr(settings, "case_storage_dir", str(folder))
    monkeypatch.setattr(service_module, "check_health", lambda registry: {})
    monkeypatch.setattr(limiter, "enabled", False)


@pytest.fixture
def tools(monkeypatch):
    return FakeTools(monkeypatch)


def local_client(**options):
    options = {"base_url": "http://localhost:8000", "client": ("127.0.0.1", 50000), "raise_server_exceptions": False} | options
    return TestClient(app, **options)


@pytest.fixture
def client(switched_on, tools):
    with local_client() as c:
        yield c


def submit(client, data=DATA, headers=CHANGE, **form):
    return client.post(URL, files={"file": ("private-name.jpg", data, "image/jpeg")}, data=form, headers=headers)


def accepted(client, **form):
    response = submit(client, **form)
    assert response.status_code == 202, response.text
    return response.json()["case_id"]


def state(client, case_id):
    return client.get(f"{URL}/{case_id}").json()["state"]


def ended(client, case_id):
    until(lambda: state(client, case_id) not in ("queued", "running", "cancelling"))
    return client.get(f"{URL}/{case_id}").json()


# ── The normal way ───────────────────────────────────────────────────


def test_from_upload_to_report(client, folder):
    response = submit(client, mode="claim", statements="Nobody edited this photo.")
    assert response.status_code == 202
    body = response.json()
    assert set(body) == {"case_id", "state", "position", "stop_reason", "error"} and body["state"] in ("queued", "running")
    status = ended(client, body["case_id"])
    assert (status["state"], status["stop_reason"], status["error"]) == ("completed", "no_useful_step", None)
    report = client.get(f"{URL}/{body['case_id']}/report")
    assert report.status_code == 200
    assert report.json()["statements"] == ["Nobody edited this photo."] and report.json()["evidence"]
    assert report.headers["cache-control"] == "no-store" and report.headers["x-content-type-options"] == "nosniff"
    assert [p.name for p in (folder / body["case_id"]).iterdir()] == ["trace.jsonl"], "the media is gone"


@pytest.mark.parametrize("form", [
    {}, {"mode": "media_only"}, {"mode": "question", "statements": "Was it edited?"},
    {"mode": "claims", "statements": ["It is a JPEG.", "Nobody edited this photo."]},
], ids=["nothing", "media_only", "question", "claims"])
def test_every_mode(client, form):
    assert ended(client, accepted(client, **form))["state"] == "completed"


# ── Who may use it ───────────────────────────────────────────────────


def refused(response, code):
    return response.status_code == 403 and response.json()["code"] == code


@pytest.mark.parametrize("method, path", ROUTES)
def test_every_route_is_guarded(client, method, path):
    """Taken from the router, so a new route is tested too."""
    assert len(ROUTES) == 4

    def ask(c=client, **headers):
        return c.request(method, path, headers=CHANGE | headers)

    assert not ask().status_code == 403
    assert refused(ask(Host="evil.example"), "host_refused")
    assert refused(ask(Origin=EVIL), "origin_refused")
    assert refused(ask(**{"X-Forwarded-For": "127.0.0.1"}), "not_local")
    assert refused(ask(local_client(client=("192.168.1.20", 4000))), "not_local")
    if method == "POST":
        assert refused(client.request(method, path), "header_missing")


@pytest.mark.parametrize("peer, ok", [
    (("127.0.0.1", 1), True), (("127.8.8.8", 1), True), (("::1", 1), True), (("::ffff:127.0.0.1", 1), True),
    (("::ffff:10.0.0.1", 1), False), (("10.0.0.1", 1), False), (("0.0.0.0", 1), False), (("localhost", 1), False), (("", 0), False),
    (None, False),
])
def test_only_connections_from_this_computer(peer, ok):
    scope = {"type": "http", "method": "GET", "client": peer, "headers": [(b"host", b"localhost")]}
    assert (problem(scope, frozenset()) is None) is ok


@pytest.mark.parametrize("hosts, ok", [
    (["localhost"], True), (["LOCALHOST:8000"], True), (["127.0.0.1:8010"], True), (["[::1]:8000"], True),
    ([], False), ([""], False), (["localhost", "evil.example"], False), (["localhost", "localhost"], False),
    (["localhost.evil.example"], False), (["evil.example:8000"], False), (["localhost:8000@evil.example"], False),
    (["localhost:"], False), (["localhost:80000000"], False), (["localhost."], False), (["127.0.0.1.nip.io"], False),
    (["2130706433"], False), (["0.0.0.0:8000"], False), (["192.168.1.5:8000"], False), (["localhost\n"], False),
])
def test_only_names_of_this_computer(hosts, ok):
    """A website can point its own name at 127.0.0.1. Its name still stands in the Host header."""
    scope = {"type": "http", "method": "GET", "client": ("127.0.0.1", 1), "headers": [(b"host", h.encode()) for h in hosts]}
    assert (problem(scope, frozenset()) is None) is ok


@pytest.mark.parametrize("headers, ok", [
    ({}, True), ({"origin": PAGE}, True), ({"origin": PAGE, "sec-fetch-site": "cross-site"}, True),
    ({"sec-fetch-site": "none"}, True), ({"sec-fetch-site": "same-origin"}, True),
    ({"sec-fetch-site": "cross-site"}, False), ({"sec-fetch-site": "same-site"}, False),
    ({"origin": "null"}, False), ({"origin": ""}, False), ({"origin": "http://localhost:9999"}, False),
    ({"origin": "https://localhost:3000"}, False), ({"origin": PAGE + ".evil.example"}, False), ({"origin": PAGE + "/"}, False),
    ({"origin": f"{PAGE}, {EVIL}"}, False),
])
def test_only_pages_of_the_app(headers, ok):
    scope = {"type": "http", "method": "GET", "client": ("127.0.0.1", 1),
             "headers": [(b"host", b"localhost"), *((k.encode(), v.encode()) for k, v in headers.items())]}
    assert (problem(scope, frozenset({PAGE})) is None) is ok


def test_origins_of_other_computers_never_count_here():
    """FRONTEND_URL and CORS_ORIGINS can open /api/analyze to a website, but not this API."""
    assert local_origins(["*", "https://app.example", "null", "", "http://localhost.evil.example", "http://192.168.1.5:3000",
                          "http://user@evil.example", PAGE, "http://127.0.0.1:5173", "http://[::1]:3000"]) == {
        PAGE, "http://127.0.0.1:5173", "http://[::1]:3000"}


REMOTE = """
from fastapi.testclient import TestClient
from app.api import app
client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))
ask = lambda path, origin: client.request("GET" if path == "/health" else "POST", path, headers={
    "Origin": origin, "X-DeepGuard-Request": "1"}).status_code
for origin in ("https://app.example", "https://other.example", "http://localhost:3000"):
    print(ask("/health", origin), ask("/api/v1/investigations", origin))
"""


def test_a_website_that_may_use_analyze_may_not_use_this():
    """The assembled app, with the two settings that open CORS to websites."""
    env = os.environ | {"FRONTEND_URL": "https://app.example", "CORS_ORIGINS": "*,https://other.example"}
    out = subprocess.run([sys.executable, "-c", REMOTE], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
    assert [x for x in out.stdout.splitlines() if x.startswith("200 ")] == ["200 403", "200 403", "200 422"], out.stderr


def test_a_page_of_the_app_can_use_it_and_read_refusals(client):
    asked = client.options(URL, headers={"Origin": PAGE, "Access-Control-Request-Method": "POST",
                                         "Access-Control-Request-Headers": "x-deepguard-request"})
    assert asked.status_code == 200 and asked.headers["access-control-allow-origin"] == PAGE
    response = submit(client, headers=CHANGE | {"Origin": PAGE, "Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 202 and response.headers["access-control-allow-origin"] == PAGE
    without = submit(client, headers={"Origin": PAGE})
    assert refused(without, "header_missing") and without.headers["access-control-allow-origin"] == PAGE


def test_another_website_can_do_nothing(client, folder):
    """A form can be sent to any address without asking. The header needs a question, and the answer is no."""
    for headers in ({"Origin": EVIL}, {"Origin": EVIL} | CHANGE, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
        response = submit(client, headers=headers)
        assert response.status_code == 403 and "access-control-allow-origin" not in response.headers
    asked = client.options(URL, headers={"Origin": EVIL, "Access-Control-Request-Method": "POST",
                                         "Access-Control-Request-Headers": "x-deepguard-request"})
    assert asked.status_code == 400 and "access-control-allow-origin" not in asked.headers
    assert list(folder.glob("case-*")) == []


async def ask_raw(receive, path=URL, method="POST", headers=(), **scope):
    sent = []

    async def send(message):
        sent.append(message)

    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "path": path, "scheme": "http",
               "raw_path": path.encode(), "query_string": b"", "root_path": "", "server": ("localhost", 8000),
               "client": ("127.0.0.1", 1), "headers": [(b"host", b"localhost"), *headers]} | scope, receive, send)
    return sent


def refuse(receive):
    """The guard alone, with a small limit. Returns what it sent, and whether the app behind it was reached."""
    sent, reached = [], []

    async def behind(*_):
        reached.append(True)

    async def send(message):
        sent.append(message)

    guard = LocalOnly(behind, frozenset(), max_discarded_bytes=1000)
    scope = {"type": "http", "method": "POST", "path": URL, "client": ("10.0.0.1", 1), "headers": [(b"host", b"localhost")]}
    asyncio.run(guard(scope, lambda: receive(sent), send))
    return sent, reached


def test_a_refused_upload_is_answered_first_and_then_thrown_away():
    parts = [True, True, False]

    async def receive(sent):
        assert sent[0]["status"] == 403 and b"not_local" in sent[1]["body"], "the answer does not wait for the upload"
        assert sent[-1]["more_body"] is True, "the connection is not ended while something is unread"
        return {"type": "http.request", "body": b"x" * 10, "more_body": parts.pop(0)}

    sent, reached = refuse(receive)
    assert parts == [] and not reached
    assert sent[-1] == {"type": "http.response.body", "body": b"", "more_body": False}


def test_a_refused_upload_cannot_go_on_for_ever(monkeypatch):
    monkeypatch.setattr(local_only, "SILENCE_SECONDS", 0.05)
    calls = []

    async def endless(_):
        calls.append(1)
        return {"type": "http.request", "body": b"x" * 100, "more_body": True}

    async def silent(_):
        await asyncio.sleep(60)

    async def gone(_):
        return {"type": "http.disconnect"}

    for receive in (endless, silent, gone):
        sent, reached = refuse(receive)
        assert sent[0]["status"] == 403 and sent[-1]["more_body"] is False and not reached
    assert len(calls) == 11, "it stops at the limit"


def test_a_path_prefix_does_not_lead_around_the_guard(client):
    async def nothing():
        return {"type": "http.request", "body": b"", "more_body": False}

    sent = asyncio.run(ask_raw(nothing, path=f"/behind{URL}/{UNKNOWN}", method="GET", root_path="/behind", client=("10.0.0.1", 1)))
    assert sent[0]["status"] == 403


# ── Requests that are not right ──────────────────────────────────────


SECRET = "do-not-repeat-this"


@pytest.mark.parametrize("request_", [
    pytest.param({}, id="nothing"),
    pytest.param({"data": {"file": SECRET}}, id="text_instead_of_a_file"),
    pytest.param({"json": {"file": SECRET}}, id="json"),
    pytest.param({"files": {"file": ("a.jpg", DATA)}, "data": {"mode": SECRET}}, id="unknown_mode"),
    pytest.param({"files": {"file": ("a.jpg", DATA)}, "data": {"mode": ["claim", "question"], "statements": SECRET}}, id="two_modes"),
    pytest.param({"files": [("file", ("a.jpg", DATA)), ("file", ("b.jpg", DATA))]}, id="two_files"),
    pytest.param({"files": {"file": ("a.jpg", DATA)}, "data": {SECRET: "x"}}, id="unknown_field"),
    pytest.param({"files": {"file": ("a.jpg", DATA)}, "data": {"external_services": "groq"}}, id="external_services"),
    pytest.param({"files": {"file": ("a.jpg", DATA)}, "data": {"mode": "claims", "statements": [SECRET] * 11}}, id="too_many"),
    pytest.param({"files": [("file", ("a.jpg", DATA)), ("statements", ("b.txt", SECRET.encode()))]}, id="file_as_statement"),
])
def test_malformed_requests_are_refused_without_repeating_them(client, folder, request_):
    response = client.post(URL, headers=CHANGE, **request_)
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"
    assert SECRET not in response.text and set(response.json()) == {"detail", "code"}
    assert list(folder.glob("case-*")) == []


@pytest.mark.parametrize("data, form", [
    (b"not a picture", {}), (b"", {}), (DATA[:300], {}), (b"\x89PNG\r\n\x1a\n" + b"x" * 50, {}),
    (DATA, {"mode": "claim"}), (DATA, {"mode": "media_only", "statements": "x"}), (DATA, {"mode": "claims", "statements": "one"}),
    (DATA, {"mode": "claim", "statements": "   "}), (DATA, {"mode": "claim", "statements": "x" * 2001}),
], ids=["text", "empty", "cut_off", "damaged", "claim_missing", "claim_too_much", "one_of_several", "blank", "too_long"])
def test_refused_files_and_texts_leave_nothing(client, folder, data, form):
    response = submit(client, data, **form)
    assert response.status_code == 400 and response.json()["code"] == "file_refused"
    assert str(folder) not in response.text and "private-name" not in response.text
    assert list(folder.glob("case-*")) == []
    assert ended(client, accepted(client))["state"] == "completed", "its place in the queue is free again"


def test_the_longest_texts_that_are_allowed_fit_into_the_trace(client):
    statements = [f"{n}" + "\U0001f600" * 1999 for n in range(investigations.MAX_STATEMENTS)]
    assert ended(client, accepted(client, mode="claims", statements=statements))["state"] == "completed"


def test_a_body_that_is_no_form_is_refused(client):
    """Starlette's own errors, which are not those of FastAPI."""
    for body in (b"x" * 1000, b"--x\r\nno header\r\n\r\n", b"--x\r\n\r\nno name\r\n--x--\r\n"):
        response = client.post(URL, headers=CHANGE | {"Content-Type": "multipart/form-data; boundary=x"}, content=body)
        assert response.status_code in (400, 422), body


def test_too_many_uploads_in_a_minute(client, monkeypatch):
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    try:
        answers = [submit(client, b"not a picture").status_code for _ in range(21)]
    finally:
        limiter.reset()
    assert answers == [400] * 20 + [429]


def test_the_upload_limit_holds_here_too(client):
    response = client.post(URL, headers=CHANGE | {"Content-Length": str(10**12)}, content=b"x")
    assert response.status_code == 400 and "MB limit" in response.json()["detail"]


@pytest.mark.parametrize("case_id", [UNKNOWN, "x", "case-" + "0" * 31, "case-" + "G" * 32, "..%2F..%2Fetc", "case-%00", "%2e%2e", UNKNOWN + "%0a"])
@pytest.mark.parametrize("method, end", [("GET", ""), ("GET", "/report"), ("POST", "/cancel")])
def test_unknown_and_malformed_ids_look_the_same(client, method, end, case_id):
    response = client.request(method, f"{URL}/{case_id}{end}", headers=CHANGE)
    assert response.status_code == 404
    if "%2" not in case_id:  # those are other paths, for which there is no route
        assert response.json() == {"detail": "There is no such investigation. It may have been deleted.", "code": "not_found"}


def test_wrong_methods_and_listing(client):
    accepted(client)
    assert client.get(URL).status_code == 405, "cases cannot be listed"
    for method in ("PUT", "PATCH", "DELETE"):
        assert client.request(method, f"{URL}/{UNKNOWN}", headers=CHANGE).status_code == 405


# ── Cases do not mix ─────────────────────────────────────────────────


def test_parallel_uploads_get_their_own_cases(client, folder):
    answers = {}

    def send(n):
        answers[n] = submit(client, photo(main={SOFTWARE: f"Program {n}"}), mode="claim", statements=f"Claim number {n} is true.")

    threads = [threading.Thread(target=send, args=(n,)) for n in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT)
    assert [answers[n].status_code for n in range(5)] == [202] * 5
    ids = [answers[n].json()["case_id"] for n in range(5)]
    assert len(set(ids)) == 5 and all(re.fullmatch(r"case-[0-9a-f]{32}", i) for i in ids)
    for n, case_id in enumerate(ids):
        assert ended(client, case_id)["case_id"] == case_id
        text = client.get(f"{URL}/{case_id}/report").text
        assert json.loads(text)["statements"] == [f"Claim number {n} is true."]
        assert not [other for other in ids if other != case_id and other in text]


# ── Full, cancelled, stopped, restarted ──────────────────────────────


def test_a_full_queue(switched_on, tools, monkeypatch):
    monkeypatch.setattr(settings, "investigation_queue_size", 1)
    gate = Gate(tools)
    with local_client() as client:
        first = accepted(client)
        gate.reached()
        second = accepted(client)
        assert client.get(f"{URL}/{second}").json()["position"] == 1
        full = submit(client)
        assert (full.status_code, full.json()["code"], full.headers["retry-after"]) == (503, "queue_full", "60")
        assert [client.get(f"{URL}/{c}/report").json()["code"] for c in (first, second)] == ["running", "queued"]
        assert client.get(f"{URL}/{first}/report").status_code == 409
        gate.open()
        assert {ended(client, c)["state"] for c in (first, second)} == {"completed"}
        assert submit(client).status_code == 202


def test_cancelling(switched_on, tools):
    gate = Gate(tools)
    with local_client() as client:
        running = accepted(client)
        gate.reached()
        waiting = accepted(client)
        now = client.post(f"{URL}/{waiting}/cancel", headers=CHANGE)
        assert now.status_code == 200 and (now.json()["state"], now.json()["stop_reason"]) == ("completed", "cancelled")
        assert client.post(f"{URL}/{running}/cancel", headers=CHANGE).json()["state"] == "cancelling"
        assert client.get(f"{URL}/{running}/report").json()["code"] == "cancelling"
        gate.open()
        assert ended(client, running)["stop_reason"] == "cancelled" and len(tools.runs) == 1
        before = client.get(f"{URL}/{running}/report").json()
        assert client.post(f"{URL}/{running}/cancel", headers=CHANGE).json()["state"] == "completed", "again does no harm"
        assert client.get(f"{URL}/{running}/report").json() == before


def test_a_restart_of_the_app_continues_the_cases(switched_on, tools):
    gate = Gate(tools)
    with local_client() as client:
        cases = [accepted(client), accepted(client)]
        gate.reached()
        timer = threading.Timer(0.3, gate.open)  # the running tool ends while the app stops
        timer.start()
    with local_client() as client:
        for case_id in cases:
            status = ended(client, case_id)
            assert (status["state"], status["stop_reason"]) == ("completed", "no_useful_step")
            assert client.get(f"{URL}/{case_id}/report").status_code == 200


@pytest.mark.parametrize("why", ["switched_off", "in_use", "broken", "no_lifespan"])
def test_without_the_service_everything_else_works(switched_on, tools, monkeypatch, folder, why):
    unlock = CaseStore(folder).lock_storage() if why == "in_use" else lambda: None
    if why == "switched_off":
        monkeypatch.setattr(settings, "investigations_enabled", False)
    if why == "broken":
        monkeypatch.setattr(CaseStore, "clean_up", lambda *a, **k: (_ for _ in ()).throw(OSError(f"{folder} is gone")))
    client = local_client()
    try:
        if why != "no_lifespan":
            client.__enter__()
        for response in (submit(client), client.get(f"{URL}/{UNKNOWN}"), client.get(f"{URL}/{UNKNOWN}/report"),
                         client.post(f"{URL}/{UNKNOWN}/cancel", headers=CHANGE)):
            assert response.status_code == 503 and response.json() == {
                "detail": "Investigations are not available at the moment.", "code": "unavailable"}
        assert client.get("/health").status_code == 200
        assert client.post("/api/analyze", files={"file": ("a.jpg", DATA, "image/jpeg")}).status_code == 200
    finally:
        if why != "no_lifespan":
            client.__exit__(None, None, None)
        unlock()


def test_while_it_shuts_down(client):
    client.app.state.investigations.stop(WAIT)
    response = submit(client)
    assert (response.status_code, response.json()["code"]) == (503, "unavailable")


def test_waiting_uploads_do_not_hold_up_other_requests(client, monkeypatch):
    """Each waits in a thread. Were they the shared ones, 60 uploads would stop the whole app."""
    service, go_on = client.app.state.investigations, threading.Event()
    monkeypatch.setattr(service, "submit", lambda *a: go_on.wait(WAIT) and (_ for _ in ()).throw(service_module.ServiceBusy()))
    uploads = [threading.Thread(target=submit, args=(client, b"x")) for _ in range(60)]
    for t in uploads:
        t.start()
    time.sleep(1)
    started = time.monotonic()
    assert client.get(f"{URL}/{UNKNOWN}").status_code == 404
    assert time.monotonic() - started < 5
    go_on.set()
    for t in uploads:
        t.join(WAIT)


def test_a_user_who_left_before_the_answer_leaves_no_work_behind(client, folder, tools):
    gate = Gate(tools)
    busy = accepted(client)
    gate.reached()
    body = (b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\n\r\n' + DATA + b"\r\n--x--\r\n")
    messages = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive():
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    client.portal.call(lambda: ask_raw(receive, headers=[
        (b"content-type", b"multipart/form-data; boundary=x"), (b"x-deepguard-request", b"1")]))
    [left] = [p.name for p in folder.glob("case-*") if p.name != busy]
    assert client.get(f"{URL}/{left}").json()["stop_reason"] == "cancelled"
    gate.open()


# ── Nothing private ──────────────────────────────────────────────────


@pytest.mark.parametrize("method, end, name", [("POST", "", "submit"), ("GET", "/" + UNKNOWN, "status"),
                                               ("GET", f"/{UNKNOWN}/report", "status"), ("POST", f"/{UNKNOWN}/cancel", "cancel")])
def test_an_internal_error_shows_only_a_reference(client, monkeypatch, caplog, method, end, name):
    def fail(*args):
        raise RuntimeError("/home/me/.env has gsk-secret")

    monkeypatch.setattr(client.app.state.investigations, name, fail)
    files = {"file": ("a.jpg", DATA)} if not end else None
    response = client.request(method, URL + end, headers=CHANGE, files=files)
    assert response.status_code == 500
    found = re.fullmatch(r"The request could not be completed\. Reference: ([0-9a-f]{12})", response.json()["detail"])
    assert found and [r.reference for r in caplog.records if r.msg == "request_failed"] == [found[1]]
    assert "secret" not in response.text


def test_a_check_that_did_not_start_is_not_the_fault_of_the_file(client, monkeypatch):
    monkeypatch.setattr(client.app.state.investigations, "submit", lambda *a: (_ for _ in ()).throw(IntakeError(NOT_CHECKED)))
    response = submit(client)
    assert (response.status_code, response.json()["code"]) == (503, "check_not_started") and response.headers["retry-after"]


def test_failed_and_damaged_cases(client, monkeypatch, folder):
    def fail(*args, **options):
        raise RuntimeError(str(folder))

    with monkeypatch.context() as patch:
        patch.setattr(service_module, "investigate", fail)
        failed = accepted(client)
        status = ended(client, failed)
    assert status["state"] == "failed" and status["error"] == {
        "code": "internal_error", "message": "The investigation ended because of an internal error."}
    assert client.get(f"{URL}/{failed}/report").json()["code"] == "failed"
    damaged = accepted(client)
    ended(client, damaged)
    trace = folder / damaged / "trace.jsonl"
    trace.write_bytes(trace.read_bytes().replace(b"media_only", b"media_0nly"))
    assert state(client, damaged) == "unreadable"
    answer = client.get(f"{URL}/{damaged}/report")
    assert (answer.status_code, answer.json()["code"]) == (409, "unreadable") and "line" not in answer.text


def keys(value):
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys(v)}
    return {k for v in value for k in keys(v)} if isinstance(value, list) else set()


def test_the_report_holds_only_what_was_chosen(switched_on, monkeypatch, folder):
    FakeTools(monkeypatch, read_metadata=EDITOR)
    with local_client() as client:
        case_id = accepted(client, mode="claim", statements="Nobody edited this photo.")
        ended(client, case_id)
        response = client.get(f"{URL}/{case_id}/report")
        internal = client.app.state.investigations.report(case_id)
    body = response.json()
    assert set(CaseReport.model_fields) - set(body) == {"takeovers", "trace"}
    assert set(ObjectiveReport.model_fields) - set(body["objectives"][0]) == {
        "policy_would_allow", "proposed_status", "proposed_by"}
    assert set(EvidenceRecord.model_fields) - set(body["evidence"][0]) == {
        "case_id", "media_sha256", "tool_fingerprint", "provider", "requested", "started", "finished",
        "has_untrusted_text", "validation_report", "proposed_relations"}
    for private in (str(folder), str(BACKEND), "private-name", "trace.jsonl", internal.trace.last_hash,
                    internal.evidence[0].tool_fingerprint, internal.evidence[0].finished.hash):
        assert private not in response.text
    assert not {"path", "folder", "fingerprint", "hash", "last_hash", "controller"} & keys(body)
    assert body["overall"] == internal.overall and len(body["evidence"]) == len(internal.evidence), "nothing is hidden or changed"


# ── /api/analyze stays as it was ─────────────────────────────────────


def test_analyze_has_no_new_conditions(client):
    for headers in ({}, {"Origin": "https://app.example"}, {"Host": "deepguard.example"}, {"X-Forwarded-For": "1.2.3.4"}):
        response = client.post("/api/analyze", files={"file": ("a.jpg", DATA, "image/jpeg")}, headers=headers)
        assert response.status_code == 200 and "cache-control" not in response.headers


def test_an_investigation_contacts_no_service_although_every_key_is_set(client, monkeypatch):
    from app.llm import provider_factory as pf
    from tests.integration.external_stub import KEYS, Internet

    monkeypatch.setattr(settings, "offline_mode", False)
    monkeypatch.setattr(pf, "_nvidia_key", "k")
    for key, value in KEYS.items():
        monkeypatch.setattr(settings, key, value)
    internet = Internet(monkeypatch)
    case_id = accepted(client, mode="claim", statements="Nobody edited this photo.")
    analysed = client.post("/api/analyze", files={"file": ("a.jpg", DATA, "image/jpeg")})
    assert analysed.status_code == 200 and ended(client, case_id)["state"] == "completed"
    assert internet.sent == []


# ── A real server with real tools ────────────────────────────────────


@contextmanager
def real_server(tmp_path, **env):
    """Uvicorn in its own process. Gives the port. What it prints is shown if the test fails."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    code = ("import pathlib, sys, uvicorn\nfrom app.reporting import audit_service\n"
            "audit_service._log_dir = lambda: pathlib.Path(sys.argv[1])\n"
            "uvicorn.run('app.api:app', host='127.0.0.1', port=int(sys.argv[2]), log_level='info')")
    log = tmp_path / "server.log"
    with open(log, "wb") as output:  # a file, because a full pipe would stop the server
        process = subprocess.Popen([sys.executable, "-c", code, str(tmp_path), str(port)], cwd=BACKEND,
                                   env=os.environ | env, stdout=output, stderr=subprocess.STDOUT)
    try:
        until(lambda: b"Uvicorn running on" in log.read_bytes() or process.poll() is not None)
        assert process.poll() is None, "the server did not start"
        yield port
        assert process.poll() is None, f"the server ended with {process.returncode}"
        assert b"Traceback" not in log.read_bytes()
    except BaseException:
        print(log.read_text(errors="replace"))  # pytest shows it with the failure
        raise
    finally:
        process.kill()
        process.wait(WAIT)


@pytest.mark.parametrize("size", [0, 1000, 640_000])
def test_a_refusal_reaches_the_client_while_it_still_uploads(tmp_path, size):
    """A server that closes a connection with unread data resets it. Windows then also throws away
    the answer, so the client sees a broken connection and not the reason."""
    with real_server(tmp_path) as port:
        for _ in range(5):
            with socket.create_connection(("127.0.0.1", port), timeout=WAIT) as c:
                c.sendall(f"POST {URL} HTTP/1.1\r\nHost: localhost\r\nContent-Length: {size}\r\n\r\n".encode())
                answer = c.recv(65536)  # it comes before the upload
                assert answer.startswith(b"HTTP/1.1 403") and b"connection: close" in answer.lower()
                for _ in range(10):
                    c.sendall(b"x" * (size // 10))  # fails on every system if the server has closed
                    time.sleep(0.005)
                while more := c.recv(65536):  # raises if the connection is reset
                    answer += more
                assert b"header_missing" in answer


def test_over_a_real_connection(tmp_path):
    env = {"INVESTIGATIONS_ENABLED": "true", "CASE_STORAGE_DIR": str(tmp_path / "cases")}
    with (real_server(tmp_path, **env) as port,
          httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=180, trust_env=False) as client):
        for _ in range(20):
            assert refused(submit(client, headers={}), "header_missing")
            assert refused(submit(client, headers=CHANGE | {"Origin": EVIL}), "origin_refused")
        assert refused(client.get(f"{URL}/{UNKNOWN}", headers={"Host": "evil.example"}), "host_refused")
        assert refused(client.get(f"{URL}/{UNKNOWN}", headers={"X-Forwarded-For": "8.8.8.8"}), "not_local")
        case_id = accepted(client, mode="claim", statements="Nobody edited this photo.")
        end = time.monotonic() + 240
        while state(client, case_id) in ("queued", "running") and time.monotonic() < end:
            time.sleep(0.3)
        report = client.get(f"{URL}/{case_id}/report")
        assert report.status_code == 200 and {t["status"] for t in report.json()["tools"]} == {"succeeded"}
        assert str(tmp_path) not in report.text

        # What the web server itself prints: it runs, and nothing about a request.
        printed = (tmp_path / "server.log").read_text(encoding="utf-8")
        events = [json.loads(x) for x in printed.splitlines() if x.startswith("{")]
        assert case_id not in printed and UNKNOWN not in printed and "GET /" not in printed and "Nobody edited" not in printed
        assert {"server", "app_started", "case_ended", "request"} <= {x["event"] for x in events}
        assert [x["code"] for x in events if x.get("status") == 403].count("header_missing") == 20
