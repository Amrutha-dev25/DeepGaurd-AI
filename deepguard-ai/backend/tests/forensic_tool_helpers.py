"""Runs one built-in tool in this process, with the checks that the gate would make."""

import tempfile
from importlib import import_module
from pathlib import Path

from app.tools import manifest as rules
from app.tools.contract import ToolContext, ToolOutput
from app.tools.registry import TOOLS_DIR

MANIFESTS = {p.parent.name: rules.parse_manifest(p.read_bytes()) for p in sorted(TOOLS_DIR.glob("*/manifest.json"))}


def use(tool: str, media: bytes | Path, **arguments):
    """The observations, checked against the manifest."""
    manifest = MANIFESTS[tool]
    rules.check_arguments(manifest, arguments)
    with tempfile.TemporaryDirectory() as folder:
        path = media
        if isinstance(media, bytes):
            path = Path(folder) / "media"
            path.write_bytes(media)
        work = Path(folder) / "work"
        work.mkdir()
        output = ToolOutput.model_validate(import_module(f"app.tools.builtin.{tool}.tool").run(
            ToolContext(path, work, arguments)))
        for artifact in output.artifacts:
            assert (work / artifact.file).stat().st_size > 0
        return rules.clean_output(manifest, output).observations
