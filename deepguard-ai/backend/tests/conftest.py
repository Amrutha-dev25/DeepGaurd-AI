"""Shared test setup: tests run offline and never spend API quota.

The app reads deepguard-ai/.env, so without this file a developer's real keys
would be used by the pipeline tests. Environment variables override .env, so
blanking them here is enough. This must run before `app` is imported.

To use real keys on purpose: set RUN_LIVE_TESTS=1.
"""

import atexit
import hashlib
import os
import shutil
import tempfile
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

# The same for logs, the audit chain and stored cases. Environment variables also reach the
# processes that tests start, which a monkeypatch does not. test_no_user_data.py checks it.
_PRIVATE = tempfile.mkdtemp(prefix="deepguard-tests-")
atexit.register(shutil.rmtree, _PRIVATE, ignore_errors=True)
os.environ["LOG_DIR"] = os.path.join(_PRIVATE, "logs")
os.environ["CASE_STORAGE_DIR"] = os.path.join(_PRIVATE, "cases")
os.environ["LOG_TO_FILE"] = "false"
PRIVATE_SETTINGS = ("INVESTIGATIONS_ENABLED", "LOG_DIR", "CASE_STORAGE_DIR", "LOG_TO_FILE")

_BACKEND = Path(__file__).resolve().parents[1]
_OWN_FOLDERS = (_BACKEND / "logs", _BACKEND / "data" / "cases")


def own_data(folders: tuple[Path, ...] = _OWN_FOLDERS) -> dict[str, tuple]:
    """Everything below these folders, at any depth, with time, size and content. It only reads.

    Links are noted and not followed. An error is raised, because a folder that cannot be
    looked at must not count as unchanged.
    """
    found: dict[str, tuple] = {}
    waiting = [folder for folder in folders if folder.exists()]
    while waiting:
        path = waiting.pop()
        about = path.lstat()
        if _is_link(path):
            found[str(path)] = ("link", about.st_mtime_ns, os.readlink(path))
        elif path.is_dir():
            found[str(path)] = ("folder", about.st_mtime_ns)
            waiting += path.iterdir()
        else:
            found[str(path)] = ("file", about.st_mtime_ns, about.st_size, _content(path))
    return found


def _is_link(path: Path) -> bool:
    """Also a Windows junction, which is_symlink() does not report and os.walk() would follow."""
    return path.is_symlink() or getattr(os.path, "isjunction", lambda _: False)(path)


def _content(path: Path) -> str:
    try:
        with path.open("rb") as source:
            return hashlib.file_digest(source, "sha256").hexdigest()
    except PermissionError:  # on Windows, a lock file that a running backend holds. Time and size still count
        return "not readable"


def changes(before: dict[str, tuple], after: dict[str, tuple]) -> list[str]:
    return sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))


def _backend_is_running() -> bool:
    """Then the folders change for a good reason."""
    from app.core import logs

    if not (_OWN_FOLDERS[0] / "app.lock").exists():
        return False
    try:
        logs.LogFile(_OWN_FOLDERS[0]).close()
    except logs.LogFileInUse:
        return True
    return False


@pytest.fixture(scope="session", autouse=True)
def _no_test_touches_own_data():
    """For the whole run, so that it also finds a test that starts the app in a way nobody thought of."""
    running, before = _backend_is_running(), own_data()
    yield
    if not (running or _backend_is_running()):
        changed = changes(before, own_data())
        assert not changed, f"a test wrote to your own data, or you used the app meanwhile: {changed}"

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
