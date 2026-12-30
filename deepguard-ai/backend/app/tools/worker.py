"""Runs inside the separate process. Started by runner.py, never imported by the app.

It installs the guard, applies the Linux limits, loads one tool, calls it once and
writes result.json into the work folder.

The guard is a Python audit hook. It stops Python code from opening other files,
using the network or starting programs. It cannot stop native code: a library such as
OpenCV opens files without telling Python. It catches mistakes and simple misuse. It
is not a sandbox against a malicious tool.
"""

import importlib
import json
import os
import sys
import threading
from pathlib import Path

_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_FORBIDDEN = ("socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.system",
              "os.startfile", "os.kill", "_winapi.CreateProcess", "winreg.", "urllib.", "http.", "ftplib.",
              "smtplib.", "pty.")
# Events whose first arguments are paths that would be changed.
_CHANGES = {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.link", "os.symlink", "os.truncate", "os.chmod",
            "os.chown", "os.utime", "shutil.rmtree", "shutil.move", "tempfile.mkstemp", "tempfile.mkdtemp",
            "_winapi.CreateJunction"}
_LISTS = {"os.listdir", "os.scandir", "os.chdir", "glob.glob"}


class BlockedAccess(PermissionError):
    pass


def _real(path: object) -> str:
    return os.path.normcase(os.path.realpath(os.fsdecode(path)))


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def install_guard(media: str, work_dir: str, code_root: str, libraries: list[str], storage_root: str) -> None:
    media, work, code, storage = _real(media), _real(work_dir), _real(code_root), _real(storage_root)
    libs = [_real(p) for p in libraries]
    null = os.path.normcase(os.devnull)

    def may_read(path: str) -> bool:
        if path == media or _inside(path, work):
            return True
        if _inside(path, storage):
            return False  # another case, or another part of this one
        if any(_inside(path, lib) for lib in libs):
            return True
        # Our own code, but no data, logs or uploads that happen to lie beside it.
        return _inside(path, code) and path.endswith((".py", ".pyc"))

    def may_list(path: str) -> bool:
        if _inside(path, work):
            return True
        if _inside(path, storage):
            return False
        return any(_inside(path, lib) for lib in libs) or path == code or (
            _inside(path, code) and os.path.exists(os.path.join(path, "__init__.py")))

    def guard(event: str, args: tuple) -> None:
        if event == "open":
            path, mode, flags = args
            if isinstance(path, int):
                return
            name = os.fsdecode(path)
            if os.path.normcase(name) == null:
                return
            real = _real(path)
            writes = (flags or 0) & _WRITE_FLAGS or (isinstance(mode, str) and set(mode) & set("wax+"))
            allowed = _inside(real, work) if writes else may_read(real)
        elif event in _CHANGES:
            paths = [a for a in args[:2] if isinstance(a, (str, bytes, os.PathLike))]
            allowed = bool(paths) and all(_inside(_real(p), work) for p in paths)
        elif event in _LISTS:
            target = args[0] if args and args[0] is not None else "."
            allowed = isinstance(target, int) or may_list(_real(target))
        else:
            allowed = not event.startswith(_FORBIDDEN)
        if not allowed:
            raise BlockedAccess(f"not allowed for a tool: {event}")

    sys.addaudithook(guard)


def end_later(seconds: float) -> None:
    """End this process by itself if the backend is gone and nobody else stops it."""
    timer = threading.Timer(seconds, os._exit, (4,))
    timer.daemon = True
    timer.start()


def limit_resources(memory_mb: int, file_bytes: int, parent: int) -> None:
    """Linux only. On Windows the runner puts this process into a job object instead."""
    if sys.platform != "linux":
        return
    import ctypes
    import resource

    limits = ((resource.RLIMIT_AS, memory_mb * 1024 * 1024), (resource.RLIMIT_FSIZE, file_bytes),
              (resource.RLIMIT_CORE, 0))
    for kind, value in limits:
        resource.setrlimit(kind, (value, value))
    ctypes.CDLL(None).prctl(1, 9)  # PR_SET_PDEATHSIG, SIGKILL: end when the backend ends
    if os.getppid() != parent:  # it ended before the line above
        raise SystemExit(3)


def main() -> None:
    work_dir = Path(sys.argv[1])
    if sys.stdin.buffer.read(1) != b"1":  # the runner first puts this process under its limits
        raise SystemExit(3)
    request = json.loads((work_dir / "request.json").read_text(encoding="utf-8"))
    sys.path[:] = [request["code_root"], *request["libraries"]]
    limit_resources(request["memory_mb"], request["file_bytes"], request["parent"])
    end_later(request["timeout_s"] + 10)
    install_guard(request["media"], str(work_dir), request["code_root"],
                  [*request["libraries"], *request["prefixes"]], request["storage_root"])

    from app.tools.contract import ToolContext, ToolOutput

    try:
        module, _, function = request["entry"].partition(":")
        tool = getattr(importlib.import_module(module), function)
        output = tool(ToolContext(Path(request["media"]), work_dir, request["arguments"]))
        if isinstance(output, ToolOutput):
            output = output.model_dump(mode="json")
        result = {"output": output}
    except BaseException as exc:  # includes SystemExit: the runner must learn what happened
        # The type only. The message could hold a path or text from the file.
        result = {"blocked": True} if isinstance(exc, BlockedAccess) else {"error": type(exc).__name__}
    try:
        text = json.dumps(result, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        text = json.dumps({"invalid": True})
    (work_dir / "result.json").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
