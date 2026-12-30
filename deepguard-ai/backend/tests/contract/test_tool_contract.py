"""Every tool must pass this: each folder in app/tools/builtin, and the test-only sample.

A new tool is picked up by itself. Its approval in this test counts for a disposable
copy only.
"""

from pathlib import Path

import pytest

from app.tools import gate
from app.tools.contract import RunStatus
from app.tools.registry import LOCK_FILE, TOOLS_DIR, ToolRegistry, read_lock
from app.tools.runner import run_isolated
from tests.contract.workspace import BACKEND, SAMPLES, Workspace

BUILTIN = TOOLS_DIR.relative_to(BACKEND)
TOOLS = [(place, p.name) for place in (BUILTIN, SAMPLES)
         for p in sorted((BACKEND / place).iterdir()) if p.is_dir() and p.name != "__pycache__"]


def example_arguments(manifest, only_required):
    examples = {"number": lambda a: a.minimum, "integer": lambda a: int(a.minimum), "boolean": lambda a: True,
                "choice": lambda a: a.options[-1], "number_list": lambda a: [a.minimum]}
    return {name: examples[a.type](a) for name, a in manifest.arguments.items() if a.required or not only_required}


@pytest.fixture(params=TOOLS, ids=lambda t: t[1])
def approved(request, tmp_path, monkeypatch):
    place, name = request.param
    space = Workspace(tmp_path / "copy", place)
    space.approve(name, monkeypatch)
    return space.registry(), name


@pytest.fixture
def files(jpg):
    from PIL import Image

    Image.open(jpg).save(jpg.with_suffix(".png"))
    Image.open(jpg).save(jpg.with_suffix(".webp"))
    return {"image/jpeg": jpg, "image/png": jpg.with_suffix(".png"), "image/webp": jpg.with_suffix(".webp"),
            "video/mp4": BACKEND / "tests" / "test_video.mp4"}


def _run(registry, name, media, media_type, arguments, tmp_path):
    allowed = gate.check(registry, name, arguments, media_type)
    storage = tmp_path / "cases"
    storage.mkdir(exist_ok=True)
    work = storage / f"work-{len(list(storage.iterdir()))}"
    work.mkdir()
    return allowed, run_isolated(allowed.spec, media, work, storage, arguments)


@pytest.mark.parametrize("only_required", [True, False])
def test_it_runs_and_returns_what_its_manifest_promises(approved, files, tmp_path, only_required):
    registry, name = approved
    [manifest] = [m for m in registry.available() if m.id == name]
    for media_type in manifest.media_types:
        allowed, result = _run(registry, name, files[media_type], media_type,
                               example_arguments(manifest, only_required), tmp_path)
        assert result.status is RunStatus.SUCCEEDED, result
        allowed.clean_output(result.output)


def test_a_damaged_file_does_no_harm(approved, tmp_path):
    registry, name = approved
    [manifest] = [m for m in registry.available() if m.id == name]
    broken = tmp_path / "broken"
    broken.write_bytes(b"\xff\xd8\xff\xe0 not really a picture")
    allowed, result = _run(registry, name, broken, manifest.media_types[0], example_arguments(manifest, True), tmp_path)
    if result.status is RunStatus.SUCCEEDED:
        allowed.clean_output(result.output)
    else:
        assert result.error_code in ("tool_error", "crashed", "timeout")


def test_the_sample_tool_is_not_approved_anywhere():
    assert "measure_size" not in LOCK_FILE.read_text(encoding="utf-8")
    assert not (TOOLS_DIR / "measure_size").exists()
    assert ToolRegistry(BACKEND / SAMPLES).unavailable == {"measure_size": "not_approved"}


def test_every_approved_tool_has_unchanged_files():
    """Fails when an approved tool, or shared code that it uses, was edited without a new approval."""
    approved = {e.tool_id for e in read_lock(LOCK_FILE).tools if e.status == "approved"}
    assert {m.id for m in ToolRegistry().available()} == approved


def test_the_real_lock_file_ships_beside_the_code():
    assert LOCK_FILE == Path(gate.__file__).with_name("tools.lock") and LOCK_FILE.is_file()
