"""Runs each approved tool once on a small bundled file, to see that it works here.

A tool that fails is switched off until the next start. This finds a missing library or a
broken installation. It says nothing about how well the tool detects anything.

Nothing calls this yet: the new system has no startup of its own before step A7.
"""

import tempfile
from pathlib import Path
from typing import Any

from app.tools import gate
from app.tools.contract import RunStatus
from app.tools.manifest import Manifest
from app.tools.registry import ToolRegistry
from app.tools.runner import run_isolated

_SAMPLES = Path(__file__).with_name("health_samples")
SAMPLE_FILES = {"image/jpeg": _SAMPLES / "sample.jpg", "video/mp4": _SAMPLES / "sample.mp4"}


def simple_arguments(manifest: Manifest) -> dict[str, Any]:
    """The required arguments, each with its first or lowest value."""
    values: dict[str, Any] = {}
    for name, wanted in manifest.arguments.items():
        if wanted.required:
            match wanted.type:
                case "choice":
                    values[name] = wanted.options[0]
                case "boolean":
                    values[name] = False
                case "integer":
                    values[name] = int(wanted.minimum)
                case "number":
                    values[name] = wanted.minimum
                case "number_list":
                    values[name] = [wanted.minimum]
    return values


def check_health(registry: ToolRegistry) -> dict[str, str]:
    """Returns "ok" or a reason for each tool. Blocks: it starts one process per tool."""
    results = {}
    for manifest in registry.available():
        media_type = next((t for t in manifest.media_types if t in SAMPLE_FILES), None)
        if media_type is None:
            results[manifest.id] = "no_sample"  # not a reason to switch it off
            continue
        try:
            arguments = simple_arguments(manifest)
            allowed = gate.check(registry, manifest.id, arguments, media_type)
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                work = root / "work"
                work.mkdir()
                result = run_isolated(allowed.spec, SAMPLE_FILES[media_type], work, root, arguments)
            if result.status is not RunStatus.SUCCEEDED:
                raise ValueError(result.error_code)
            allowed.clean_output(result.output)
        except (gate.Refused, ValueError, OSError):
            results[manifest.id] = "unhealthy"
            registry.switch_off(manifest.id, "unhealthy")
        else:
            results[manifest.id] = "ok"
    return results
