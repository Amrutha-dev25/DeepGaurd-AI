"""Keeps the package structure honest: resolvable imports, no cycles, clear layers."""

import ast
import importlib
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
APP = BACKEND / "app"
PACKAGES = {"api", "core", "media", "forensics", "detectors", "investigator", "llm", "reporting", "investigation", "tools"}

# What each package may import from. Lower layers never reach up.
ALLOWED = {
    "core": set(),
    "media": {"core"},
    "forensics": {"core", "media"},
    "detectors": {"core"},
    "llm": {"core"},
    "tools": {"media"},  # only the built-in tools, for reading file parts
    "investigation": {"core", "media", "tools"},
    "reporting": {"core", "llm"},
    "investigator": {"core", "media", "forensics", "detectors", "llm", "reporting"},
    "api": {"core", "media", "llm", "investigator", "investigation", "tools"},
}


def _module_name(path: Path) -> str:
    return ".".join(path.relative_to(BACKEND).with_suffix("").parts).removesuffix(".__init__")


MODULES = {_module_name(p): p for p in APP.rglob("*.py")}


def _app_imports(path: Path) -> set[str]:
    """Every app module a file imports, including imports inside functions."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names if a.name.split(".")[0] == "app"}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"relative import in {path}"
            if node.module and node.module.split(".")[0] == "app":
                names = {f"{node.module}.{a.name}" for a in node.names}
                found |= {n if n in MODULES else node.module for n in names}
    return found


def test_only_the_agreed_packages_exist():
    assert {name.split(".")[1] for name in MODULES if name != "app"} == PACKAGES


@pytest.mark.parametrize("name", sorted(MODULES))
def test_every_module_imports(name):
    importlib.import_module(name)


def test_no_references_to_modules_that_do_not_exist():
    missing = {
        (str(path.relative_to(BACKEND)), target)
        for path in [*APP.rglob("*.py"), *(BACKEND / "tests").rglob("*.py")]
        for target in _app_imports(path)
        if target not in MODULES
    }
    assert missing == set()


@pytest.mark.parametrize("package", sorted(ALLOWED))
def test_layers(package):
    used = {
        target.split(".")[1]
        for name, path in MODULES.items() if name.split(".")[1:2] == [package]
        for target in _app_imports(path)
    }
    assert used - {package} <= ALLOWED[package]


@pytest.mark.parametrize("name", ["models", "events", "transitions", "trace"])
def test_the_trace_format_depends_on_nothing_else(name):
    """Replay must stay possible without settings, storage or tools."""
    assert {t.split(".")[1] for t in _app_imports(APP / "investigation" / f"{name}.py")} <= {"investigation"}
    assert not _app_imports(APP / "investigation" / f"{name}.py") & {
        f"app.investigation.{x}" for x in ("storage", "intake", "execution")}


def test_the_api_reaches_investigations_only_through_the_service():
    """It may hand over requests and read answers. It may not run a tool, a loop or open a case."""
    used = {t for name, path in MODULES.items() if name.startswith("app.api") for t in _app_imports(path)}
    assert {t for t in used if t.startswith(("app.investigation.", "app.tools"))} == {
        "app.investigation.service", "app.investigation.storage", "app.investigation.intake", "app.investigation.models",
        "app.investigation.report", "app.investigation.trace", "app.tools.registry"}
    assert not {"open_case", "investigate", "execute_requested", "execute", "delete", "artifact_path", "trace_path"} & _calls(
        APP / "api" / "investigations.py")


def _calls(path: Path) -> set[str]:
    calls = [n.func for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.Call)]
    return {f.id if isinstance(f, ast.Name) else getattr(f, "attr", "") for f in calls}


def test_tools_run_only_behind_the_gate():
    """Intake may start its own fixed file check, and health.py asks the gate itself.
    Everything else goes through execute_requested()."""
    assert {name for name, path in MODULES.items() if "run_isolated" in _calls(path)} == {
        "app.investigation.execution", "app.investigation.intake", "app.tools.health"}
    assert "check" in _calls(MODULES["app.tools.health"])
    users = {name for name, path in MODULES.items() if "app.investigation.execution" in _app_imports(path)}
    assert not {name for name in users if "execute" in _calls(MODULES[name])}


def test_the_loop_and_the_investigators_name_no_tool():
    """A new tool must not need a change there. What a tool can answer is in policy.py."""
    tools = {p.parent.name for p in (APP / "tools" / "builtin").glob("*/manifest.json")}
    assert len(tools) >= 6
    paths = [APP / "investigation" / "loop.py", APP / "investigation" / "limits.py",
             *(APP / "investigation" / "investigators").glob("*.py")]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert not [t for t in tools if t in text], path.name


def test_an_investigator_cannot_reach_files_tools_or_the_network():
    """It gets a briefing and returns text. So nothing else may be imported there."""
    allowed = {"collections.abc", "dataclasses", "json", "math", "re", "typing", "pydantic", "app.investigation.models",
               "app.investigation.policy", "app.investigation.embedded", "app.investigation.investigators.base",
               "app.investigation.investigators.claims", "app.investigation.investigators"}
    for path in (APP / "investigation" / "investigators").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) else [])
            assert set(names) <= allowed, path.name
        assert not {"open", "exec", "eval", "__import__", "compile"} & (_calls(path) - {"compile"}), path.name


def test_only_built_in_tools_use_other_packages():
    for name, path in MODULES.items():
        if name.startswith("app.tools") and not name.startswith("app.tools.builtin."):
            assert {t.split(".")[1] for t in _app_imports(path)} <= {"tools"}, name
        if name.startswith("app.tools.builtin."):
            assert _app_imports(path) <= {"app.media.file_parts"}, name


def test_the_app_cannot_approve_tools():
    """Approval is a command for the developer. Nothing else may import it or write the lock file."""
    assert not {name for name, path in MODULES.items() if "app.tools.approve" in _app_imports(path)}
    code = "import sys, app.api, app.investigation.execution; print('app.tools.approve' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, timeout=120)
    assert out.stdout.split()[-1:] == ["False"], out.stderr
    assert {name for name, path in MODULES.items()
            if "tools.lock" in path.read_text(encoding="utf-8")} <= {
                "app.tools.approve", "app.tools.registry"}


def test_no_circular_imports():
    graph = {name: _app_imports(path) - {name} for name, path in MODULES.items()}

    def reaches(start: str, goal: str, seen: set[str]) -> bool:
        for nxt in graph.get(start, ()):
            if nxt == goal or (nxt not in seen and not seen.add(nxt) and reaches(nxt, goal, seen)):
                return True
        return False

    assert [name for name in graph if reaches(name, name, set())] == []


def test_settings_load_without_the_web_server():
    code = "import sys, app.core.verdict, app.core.config; print('fastapi' in sys.modules, 'app.api' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == ["False", "False"], out.stderr


def test_files_are_still_read_and_written_in_the_same_places():
    from app.api.uploads import UPLOAD_DIR
    from app.core import config
    from app.reporting import audit_service

    assert Path(config._env_file) == BACKEND.parent / ".env"
    assert UPLOAD_DIR == APP / "uploads"
    assert Path(audit_service.__file__).resolve().parents[2] / "logs" == BACKEND / "logs"


def test_long_test_names_are_refused():
    """They work on Linux and fail on Windows, so the limit must hold everywhere."""
    from types import SimpleNamespace

    from tests.conftest import LONGEST_TEST_NAME, pytest_collection_modifyitems

    start = "tests/test_x.py::test_y["
    pytest_collection_modifyitems([SimpleNamespace(nodeid=start.ljust(LONGEST_TEST_NAME, "a"))])
    with pytest.raises(pytest.UsageError, match=r"test_x.py::test_y$"):
        pytest_collection_modifyitems([SimpleNamespace(nodeid=start + "\\x00" * 500)])


def test_the_public_routes_are_exactly_these():
    from app.api import app

    assert {(m, p) for p, methods in app.openapi()["paths"].items() for m in methods} == {
        ("get", "/"), ("get", "/health"), ("get", "/health/ready"), ("get", "/livez"),
        ("get", "/readyz"), ("post", "/api/analyze"),
        ("post", "/api/v1/investigations"), ("get", "/api/v1/investigations/{case_id}"),
        ("post", "/api/v1/investigations/{case_id}/cancel"), ("get", "/api/v1/investigations/{case_id}/report"),
    }, "there is no way to list cases, on purpose: whoever knows a case ID can read the case"
