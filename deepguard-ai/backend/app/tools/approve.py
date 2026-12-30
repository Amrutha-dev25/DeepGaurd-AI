"""Command for the developer: approve, disable, enable or retire a tool.

    python -m app.tools.approve check <tool>

It changes tools.lock, which takes effect once you commit it and restart the app. The
running app never imports this file. See docs/TOOL_REGISTRY.md.
"""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from app.tools.fingerprint import CODE_ROOT, ToolCode, ToolProblem, read_tool
from app.tools.registry import (
    LOCK_FILE,
    TOOLS_DIR,
    Lock,
    LockEntry,
    ToolUnavailable,
    read_lock,
)

# Not forbidden, but worth a close look during review.
_SENSITIVE = {"cffi", "ctypes", "http", "importlib", "marshal", "multiprocessing", "pickle", "runpy", "socket",
              "ssl", "subprocess", "urllib"}


class Stop(Exception):
    """Nothing was changed. The message tells the developer why."""


def _show(tool: ToolCode) -> None:
    print(json.dumps(tool.manifest.model_dump(mode="json"), indent=2, ensure_ascii=True))
    print("\nProject files that will be locked:")
    for file, digest in tool.code.files.items():
        print(f"  {digest[:16]}  {file}")
    print("\nLibraries it imports:", ", ".join(tool.imports) or "none")
    if risky := sorted(_SENSITIVE & set(tool.imports)):
        print("LOOK CLOSELY at the use of:", ", ".join(risky))
    print(f"\n{tool.manifest.id} {tool.manifest.version}\nFingerprint {tool.fingerprint}")


def _confirm(action: str, tool: ToolCode) -> None:
    """Asks a person. It cannot prove that a person answers, so the Git diff is reviewed too."""
    if os.environ.get("DEEPGUARD_TOOL_PROCESS") or not sys.stdin.isatty():
        raise Stop(f"To {action} a tool, run this yourself in a terminal.")
    wanted = f"{tool.manifest.id} {tool.manifest.version}"
    if input(f'\nType "{wanted}" to {action} it: ').strip() != wanted:
        raise Stop("That was not the name and version.")


def _write(path: Path, entries: list[LockEntry]) -> None:
    lock = Lock(format=1, tools=tuple(sorted(entries, key=lambda e: (e.tool_id, [int(n) for n in e.version.split(".")]))))
    temporary = path.with_name(path.name + ".new")
    temporary.write_text(json.dumps(lock.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def _changed(entries: list[LockEntry], entry: LockEntry, status: str) -> list[LockEntry]:
    return [e.model_copy(update={"status": status}) if e is entry else e for e in entries]


def run(command: str, tool_id: str, tools_dir: Path = TOOLS_DIR, lock_file: Path = LOCK_FILE,
        code_root: Path = CODE_ROOT) -> str:
    lock = read_lock(lock_file)
    entries, current = list(lock.tools), lock.current(tool_id)

    if command in ("disable", "retire"):  # taking rights away needs no confirmation
        if current is None or current.status == "retired" or (command == "disable" and current.status == "disabled"):
            raise Stop(f"There is nothing to {command}.")
        _write(lock_file, _changed(entries, current, f"{command}d"))
        return f"{tool_id} {current.version} is now {command}d."

    if tool_id not in {p.name for p in tools_dir.iterdir()}:
        raise Stop("There is no such tool folder.")
    tool = read_tool(tools_dir / tool_id, code_root)
    version = tool.manifest.version
    same_version = next((e for e in entries if (e.tool_id, e.version) == (tool_id, version)), None)
    _show(tool)
    if same_version and same_version.fingerprint != tool.fingerprint:
        raise Stop(f"Version {version} was approved with different code. Raise the version in manifest.json.")
    if command == "check":
        return f"The form is correct. Status in tools.lock: {same_version.status if same_version else 'not approved'}."

    if same_version and same_version.status == "approved":
        raise Stop("This version is approved already.")
    if command == "enable" and not (same_version and same_version.status == "disabled"):
        raise Stop("Only a disabled version can be enabled. Use approve.")
    if command == "approve" and same_version and same_version.status == "disabled":
        raise Stop("This version is disabled. Use enable.")
    _confirm(command, tool)
    if read_tool(tools_dir / tool_id, code_root).fingerprint != tool.fingerprint or read_lock(lock_file) != lock:
        raise Stop("The files changed while you were reading. Start again.")

    if command == "approve":  # also brings back a retired version, if its code is the same
        kept = [e.model_copy(update={"status": "retired"}) if e.tool_id == tool_id else e
                for e in entries if e is not same_version]
        entries = [*kept, LockEntry(tool_id=tool_id, version=version, fingerprint=tool.fingerprint, status="approved",
                                    approved_on=datetime.now(UTC).date().isoformat())]
    else:
        entries = _changed(entries, same_version, "approved")
    _write(lock_file, entries)
    return f"{tool_id} {version} is approved. Review and commit tools.lock, then restart the app."


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.tools.approve", description="Manage approved tools.")
    parser.add_argument("command", choices=["check", "approve", "disable", "enable", "retire"])
    parser.add_argument("tool")
    chosen = parser.parse_args()
    try:
        print(run(chosen.command, chosen.tool))
    except (Stop, ToolProblem, ToolUnavailable) as exc:
        print(f"Stopped, nothing was changed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
