"""Plants secrets everywhere a user, a file, a provider or an error could put one, and looks for them
in everything the app writes: console, errors, log files and audit chain.

The app runs in a process of its own, with its real start, middleware, pipeline, provider libraries,
service and storage. Only the internet is replaced, and the forensic tools in the failing cases.
"""

import base64
import json
import os
import re
import subprocess
import sys
from urllib.parse import quote

import pytest

from tests.contract.workspace import BACKEND

PLACES = ("FILENAME", "CAPTION", "ARTIST", "CLAIM", "QUERY", "HEADER", "PATHPART", "MODELSAYS", "PROVIDERERROR", "EXCEPTION",
          "NOTE", "ANALYSISERROR", "FIELDNAME", "PIXELS")
MARKS = {place: f"Planted{place.title()}Zq" for place in PLACES}
KEYS = {"GROQ_API_KEY": "gsk_9fK2mQ7xL4pR8sT1vW3yZ6aB", "GOOGLE_API_KEY": "AIzaSyD4x7Q2w9E5r8T1y6U3i0OpLkJhGf",
        "PRIMARY_API_KEY": "nvapi-7Hk3Lm9Qw2Er5Ty8Ui1Op4As6Df", "TAVILY_API_KEY": "tvly-dev-5Gh8Jk2Lz7Xc4Vb9Nm1Qw",
        "SIGHTENGINE_API_USER": "1928374650", "SIGHTENGINE_API_SECRET": "xK7pQ2mR9sT4vW8yZ3aB6cD"}

RUN = r'''
import io, json, sys, time
from contextlib import suppress
import pytest
from fastapi.testclient import TestClient
from PIL import Image

MARKS, scenario = json.loads(sys.argv[1]), sys.argv[2]
from app.api import app
from app.core.config import settings
from app.investigation import service
from tests.integration import external_stub
from tests.integration.loop_cases import FakeTools

patch = pytest.MonkeyPatch()
external_stub.SEEN = MARKS["MODELSAYS"]
internet = external_stub.Internet(patch)
patch.setattr(settings, "offline_mode", False)
patch.setattr(settings, "sightengine_enabled", True)
patch.setattr(settings, "enable_gemini_fallback", True)
patch.setattr(settings, "max_retries_primary", 0)
if scenario == "providers_fail":
    internet.status = 500
    patch.setattr(internet, "answer", lambda *a: {"error": {"message": MARKS["PROVIDERERROR"], "type": "usage_limit"}})
elif scenario == "providers_break":
    def broken(*args):
        raise RuntimeError(MARKS["EXCEPTION"] + "\nERROR forged line")
    patch.setattr(internet, "note", broken)
elif scenario == "replies_are_rubbish":
    patch.setattr(internet, "answer", lambda service, body: {"choices": [{"index": 0, "finish_reason": "stop", "message": {
        "role": "assistant", "content": MARKS["MODELSAYS"] + " {not json"}}], "id": "x", "object": "chat.completion",
        "created": 1, "model": "m", "candidates": [{"content": {"role": "model", "parts": [{"text": MARKS["MODELSAYS"]}]}}]})

exif = Image.Exif()
exif[270], exif[315], exif[305] = MARKS["CAPTION"], MARKS["ARTIST"], "Photoshop\nERROR forged line \x1b[31m"
data = io.BytesIO()
picture = Image.effect_noise((400, 300), 40).convert("RGB")
picture.save(data, "JPEG", exif=exif)
data = data.getvalue() + MARKS["PIXELS"].encode() * 3
change = {"X-DeepGuard-Request": "1", "X-Planted": MARKS["HEADER"], "User-Agent": MARKS["HEADER"], "Cookie": MARKS["HEADER"]}
file = {"file": (MARKS["FILENAME"] + ".jpg", data, "image/jpeg")}
url = "/api/v1/investigations"

def finished(client, case_id):
    end = time.monotonic() + 90
    while time.monotonic() < end:
        state = client.get(f"{url}/{case_id}", headers=change).json()["state"]
        if state not in ("queued", "running", "cancelling"):
            return state
        time.sleep(0.05)

def fail(case, *args, **options):
    """What a bug in our own code looks like: pydantic puts the input into its message."""
    from app.investigation.models import Stop
    try:
        Stop(reason=case.state.input.statements[0], explanation=str(case.folder))
    except ValueError as exc:
        exc.add_note(MARKS["NOTE"])
        raise RuntimeError(MARKS["EXCEPTION"]) from exc

FakeTools(patch)
patch.setattr(service, "check_health", lambda registry: {})
ids, answers = [], []
with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1), raise_server_exceptions=False) as client:
    send = lambda path, **more: client.post(path, headers=change, **more)
    answers.append(send(f"/api/analyze?q={MARKS['QUERY']}", files=file,
                        data={"external_services": "sightengine,nvidia,gemini,groq,tavily"}).status_code)
    claim = {"mode": "claim", "statements": "Nobody edited this photo. " + MARKS["CLAIM"] + "\nERROR forged line"}
    for broken in (False, True):
        with patch.context() as local:
            if broken:
                local.setattr(service, "investigate", fail)
            ids.append(send(url, files=file, data=claim).json()["case_id"])
            answers.append(finished(client, ids[-1]))
    client.get(f"{url}/{ids[0]}/report?q={MARKS['QUERY']}", headers=change)
    send(url, files=file, data={MARKS["FIELDNAME"]: MARKS["CLAIM"]})
    client.post(url, headers=change | {"Content-Type": "multipart/form-data; boundary=x"}, content=MARKS["CLAIM"])
    client.get(f"/{MARKS['PATHPART']}?q={MARKS['QUERY']}", headers=change)
    client.get(f"{url}/{MARKS['PATHPART']}", headers=change)
    client.post(url, files=file)
    from app.api import routes
    async def explode(**options):
        raise RuntimeError(MARKS["ANALYSISERROR"] + str(options)[:5000])
    with patch.context() as local:
        local.setattr(routes, "run_pipeline", explode)
        answers.append(send("/api/analyze", files=file).status_code)
    with patch.context() as local:
        local.setattr(client.app.state.investigations, "status", lambda case_id: 1 / 0)
        client.get(f"{url}/{ids[0]}", headers=change)
import os
with open(os.environ["RESULT_FILE"], "w") as result:
    json.dump({"ids": ids, "answers": answers, "sent": len(internet.sent)}, result)
'''


def forms(secret):
    """How a text can look after it went through JSON, an address or base64."""
    raw = secret.encode()
    yield secret
    yield secret[::-1]
    yield quote(secret, safe="")
    yield raw.hex()
    yield "".join(f"\\u{ord(c):04x}" for c in secret)
    for shift in range(3):  # inside a longer text that was encoded as a whole
        yield base64.b64encode(b"\0" * shift + raw).decode()[4 if shift else 0:-4]


@pytest.mark.parametrize("scenario", ["all_work", "providers_fail", "providers_break", "replies_are_rubbish"])
@pytest.mark.parametrize("level", ["INFO", "DEBUG"])
def test_nothing_planted_reaches_any_output(tmp_path, level, scenario):
    result = tmp_path / "result.json"
    env = os.environ | KEYS | {
        "LOG_LEVEL": level, "LOG_TO_FILE": "true", "LOG_DIR": str(tmp_path / "logs"), "CASE_STORAGE_DIR": str(tmp_path / "cases"),
        "INVESTIGATIONS_ENABLED": "true", "RESULT_FILE": str(result), "OFFLINE_MODE": "false"}
    if level == "DEBUG":  # the switches with which these libraries print whole requests
        env |= {"OPENAI_LOG": "debug", "LITELLM_LOG": "DEBUG", "PYTHONASYNCIODEBUG": "1", "HTTPX_LOG_LEVEL": "debug"}
    out = subprocess.run([sys.executable, "-c", RUN, json.dumps(MARKS), scenario], cwd=BACKEND, env=env,
                         capture_output=True, timeout=300)
    console, errors = out.stdout.decode("utf-8", "replace"), out.stderr.decode("utf-8", "replace")
    assert out.returncode == 0, errors[-3000:]
    done = json.loads(result.read_text())
    assert done["answers"] == [200, "completed", "failed", 500], "the app did its work"
    assert done["sent"] or scenario == "providers_break"

    written = {p.name: p.read_text(encoding="utf-8") for p in (tmp_path / "logs").iterdir() if p.suffix == ".jsonl"}
    assert {"app.jsonl", "audit_chain.jsonl"} <= set(written)
    everything = {"console": console, "errors": errors} | written
    private = MARKS | KEYS | {"folder": str(tmp_path), "code": str(BACKEND)} | {f"case {n}": i for n, i in enumerate(done["ids"])}
    found = {(where, what) for where, text in everything.items() for what, secret in private.items()
             for form in forms(secret) if form in text}
    assert found == set()

    lines = [json.loads(x) for x in written["app.jsonl"].splitlines()]  # each line is complete JSON
    for line in lines:
        assert line["event"] != "message_withheld" and "dropped" not in line, line
    assert not [x for x in console.splitlines() if x.startswith("ERROR") or ("\x1b" in x and "LiteLLM" not in x)]
    assert "Traceback" not in console + errors

    # And it is still of use: one can follow a case, and find the error that a user reports.
    first, second = (re.search(r"\w+", x)[0] for x in map(_ref, done["ids"]))
    story = [x["event"] for x in lines if x.get("case") == first]
    assert story[:2] == ["case_accepted", "case_started"] or story[:2] == ["case_started", "case_accepted"]
    assert story[-1] == "case_ended"
    [ended] = [x for x in lines if x.get("case") == first and x["event"] == "case_ended"]
    assert ended["state"] == "completed" and ended["count"] >= 1 and ended["duration_ms"] >= 0
    [failed] = [x for x in lines if x.get("case") == second and x["event"] == "case_failed"]
    assert [e["type"] for e in failed["exception"]] == ["RuntimeError", "pydantic_core._pydantic_core.ValidationError"]
    assert len([x for x in lines if x["event"] == "request_failed" and re.fullmatch("[0-9a-f]{12}", x["reference"])]) == 2
    requests = [x for x in lines if x["event"] == "request"]
    assert {(x.get("route"), x["status"], x.get("code")) for x in requests} >= {
        ("/api/analyze", 200, None), ("/api/analyze", 500, None), ("/api/v1/investigations", 202, None),
        ("/api/v1/investigations", 422, "invalid_request"), (None, 403, "header_missing"), (None, 404, None),
        ("/api/v1/investigations/{case_id}", 404, "not_found"), ("/api/v1/investigations/{case_id}/report", 200, None)}
    polls = [x for x in requests if x.get("route") == "/api/v1/investigations/{case_id}" and x["status"] == 200]
    assert bool(polls) == (level == "DEBUG"), "waiting for a result does not fill the log"


def _ref(case_id):
    from app.core.logs import case_ref

    return case_ref(case_id)
