"""Decides whether one requested tool call may run. Code only: no model has a say here.

Checked: name, approval, code, media type, arguments, permissions and limits of the tool.
How many calls a case may make is decided by the loop (step A6).
"""

from dataclasses import dataclass
from typing import Any

from app.tools import manifest as rules
from app.tools.contract import ToolOutput, ToolSpec
from app.tools.manifest import Manifest, ManifestError
from app.tools.registry import ToolRegistry, ToolUnavailable


class Refused(Exception):
    """The code and message are ours, so they can go into the trace."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Allowed:
    spec: ToolSpec
    manifest: Manifest

    def clean_output(self, output: ToolOutput) -> ToolOutput:
        return rules.clean_output(self.manifest, output)


def check(registry: ToolRegistry, tool_id: str, arguments: dict[str, Any], media_type: str) -> Allowed:
    """Everything needed to run the call, or Refused."""
    try:
        tool = registry.verified(tool_id)
    except ToolUnavailable as problem:
        raise Refused(problem.code, problem.message) from problem
    manifest = tool.manifest
    # The manifest was checked against these when it was read. This keeps the gate safe by itself.
    if (manifest.permissions.network != "none" or manifest.permissions.files != "case_media_read_only"
            or manifest.limits.seconds > rules.MAX_SECONDS or manifest.limits.memory_mb > rules.MAX_MEMORY_MB):
        raise Refused("not_permitted", "This tool asks for more than any tool may have.")
    if media_type not in manifest.media_types:
        raise Refused("wrong_media_type", "This tool cannot read this type of file.")
    try:
        rules.check_arguments(manifest, arguments)
    except ManifestError as exc:
        raise Refused("invalid_arguments", str(exc)) from exc
    return Allowed(manifest=manifest, spec=ToolSpec(
        tool_id=manifest.id, version=manifest.version, entry=tool.entry, evidence_type=manifest.evidence_type,
        independence_group=manifest.independence_group, limits=manifest.cannot_show,
        timeout_s=manifest.limits.seconds, memory_mb=manifest.limits.memory_mb,
        validation_report=manifest.validation.report, code=tool.code))
