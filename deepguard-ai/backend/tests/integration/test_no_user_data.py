"""Tests must leave the developer's own logs, audit chain and cases alone, also in processes they start."""

import json
import os
import subprocess
import sys

import pytest

from tests.conftest import _OWN_FOLDERS, changes, own_data
from tests.contract.workspace import BACKEND
from tests.integration.test_tool_runner import link_folder

ANALYSE = """
import io, json
from fastapi.testclient import TestClient
from PIL import Image
from app.api import app
from app.investigation.storage import CaseStore
from app.reporting import audit_service
buf = io.BytesIO(); Image.effect_noise((120, 100), 50).convert("RGB").save(buf, "JPEG")
with TestClient(app) as c:
    status = c.post("/api/analyze", files={"file": ("a.jpg", buf.getvalue(), "image/jpeg")}).status_code
print("RESULT" + json.dumps([status, str(audit_service._chain_path()), str(CaseStore().root), audit_service.verify_chain()["status"]]))
"""


def test_a_process_started_by_a_test_writes_to_a_temporary_folder():
    """This is how test_consent.py starts the app. It used to add three entries to the real audit chain."""
    before = own_data()
    out = subprocess.run([sys.executable, "-c", ANALYSE], cwd=BACKEND, capture_output=True, text=True, timeout=180)
    status, chain, cases, verified = json.loads(out.stdout.split("RESULT")[1].splitlines()[0])
    assert status == 200 and verified == "ok"
    for path in (chain, cases):
        assert os.path.realpath(path).startswith(os.path.realpath(os.environ["LOG_DIR"]).removesuffix("logs"))
    assert changes(before, own_data()) == []


def test_the_app_itself_still_uses_its_own_folder(monkeypatch):
    """Only the place can be set. Format and retention of the audit chain are as before."""
    from app.core import logs
    from app.core.config import Settings

    monkeypatch.delenv("LOG_DIR")
    monkeypatch.delenv("LOG_TO_FILE")
    settings = Settings(_env_file=None)
    assert (settings.log_dir, settings.log_to_file) == ("", True) and logs.DEFAULT_DIR == BACKEND / "logs"


# ── The snapshot itself, tried out on a copy of such folders ─────────


@pytest.fixture
def folders(tmp_path):
    """Logs and two cases, as they look on a developer's computer."""
    logs, cases = tmp_path / "own" / "logs", tmp_path / "own" / "cases"
    for case in ("case-a", "case-b"):
        (cases / case / "artifacts").mkdir(parents=True)
        (cases / case / "work" / "act-1").mkdir(parents=True)
        (cases / case / "trace.jsonl").write_bytes(b"{}\n")
        (cases / case / "artifacts" / "abc").write_bytes(b"a frame")
    logs.mkdir()
    (logs / "audit_chain.jsonl").write_bytes(b"{}\n")
    return logs, cases


def same_size_and_time(path):
    before = path.stat()
    path.write_bytes(path.read_bytes()[::-1])
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def quietly(action):
    """Does something in a folder and puts the time of the folder back, so that only the entry itself shows it."""
    def act(path):
        before = path.parent.stat()
        action(path)
        os.utime(path.parent, ns=(before.st_atime_ns, before.st_mtime_ns))
    return act


@pytest.mark.parametrize("where, action", [
    pytest.param("cases/case-a/trace.jsonl", lambda p: p.open("ab").write(b"{}\n"), id="a_trace_grows"),
    pytest.param("cases/case-a/trace.jsonl", same_size_and_time, id="same_size_and_time"),
    pytest.param("cases/case-b/artifacts/abc", same_size_and_time, id="deeper"),
    pytest.param("cases/case-b/artifacts/abc", quietly(lambda p: p.unlink()), id="deleted"),
    pytest.param("cases/case-b/work/act-1/new", quietly(lambda p: p.write_bytes(b"")), id="created_deep_down"),
    pytest.param("cases/case-b/work/act-1/new", quietly(lambda p: p.mkdir()), id="an_empty_folder"),
    pytest.param("cases/case-b/work/act-1", quietly(lambda p: p.rmdir()), id="a_folder_deleted"),
    pytest.param("cases/case-a/media.jpg", quietly(lambda p: p.write_bytes(b"x")), id="created"),
    pytest.param("cases/case-c", lambda p: p.mkdir(), id="a_new_case"),
    pytest.param("logs/audit_chain.jsonl", lambda p: p.open("ab").write(b"{}\n"), id="the_audit_chain"),
    pytest.param("logs/app.jsonl", quietly(lambda p: p.write_bytes(b"")), id="a_new_log"),
])
def test_a_change_at_any_depth_is_noticed(folders, where, action):
    before = own_data(folders)
    path = folders[0].parent / where
    action(path)
    assert str(path) in changes(before, own_data(folders))


def test_looking_changes_nothing_and_finds_everything(folders):
    first, second = own_data(folders), own_data(folders)
    assert changes(first, second) == []
    assert len(first) == 2 + 1 + 2 * 6, "both folders, the chain, and for each case six entries"


def test_links_are_noted_and_not_followed(folders, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = folders[1] / "case-a" / "link"
    link_folder(link, outside)
    before = own_data(folders)
    assert str(link) in before
    (outside / "private.txt").write_text("x")
    assert not [p for p in own_data(folders) if "private" in p]


def test_folders_that_appear_or_are_missing(tmp_path):
    missing = (tmp_path / "logs", tmp_path / "cases")
    assert own_data(missing) == {}
    missing[1].mkdir()
    assert changes({}, own_data(missing)) == [str(missing[1])]


def test_the_guard_of_the_whole_run_looks_at_the_real_folders():
    assert _OWN_FOLDERS == (BACKEND / "logs", BACKEND / "data" / "cases")
