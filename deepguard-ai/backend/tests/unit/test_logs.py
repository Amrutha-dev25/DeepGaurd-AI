"""The log lines themselves: what gets in, what stays out, and what happens when writing fails."""

import ast
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import tracemalloc
from pathlib import Path

import pytest

from app.core import logs
from tests.contract.workspace import BACKEND
from tests.unit.test_architecture import MODULES

SECRET = "PLANTED-SECRET-7c1f"
CASE = "case-" + "ab" * 16


def line(msg="tool_failed", *args, name="app.tools.runner", level=logging.WARNING, exc=None, **extra):
    record = logging.LogRecord(name, level, "x.py", 7, msg, args, exc and (type(exc), exc, exc.__traceback__))
    record.__dict__.update(extra)
    text = logs.to_line(record)
    assert text.isascii() and "\n" not in text and "\r" not in text and "\x1b" not in text and len(text) <= logs.MAX_LINE_BYTES
    return json.loads(text)


# ── What gets in ─────────────────────────────────────────────────────


def test_a_line_has_a_fixed_form():
    got = line(tool_id="read_metadata", code="timeout", duration_ms=12.5, count=3)
    assert list(got) == ["time", "level", "logger", "event", "tool_id", "code", "duration_ms", "count"]
    assert got["level"] == "WARNING" and got["event"] == "tool_failed" and got["time"].endswith("+00:00")


GOOD = {
    "case": logs.case_ref(CASE), "request": "0123456789ab", "reference": "0123456789ab", "code": "queue_full", "state": "completed",
    "stop_reason": "no_useful_step", "tool_id": "read_metadata", "check": "exif", "stage": "router", "agent": "analysis_agent",
    "service": "groq", "mode": "offline", "model": "nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b", "error": "json.JSONDecodeError",
    "setting": "ROUTER_ENDPOINT", "method": "POST", "route": "/api/v1/investigations/{case_id}/report", "status": 200,
    "duration_ms": 1.5, "count": 3, "limit": 45, "attempt": 1, "usable": True, "degraded": False}


def test_every_field_has_a_form_that_is_tested():
    assert set(GOOD) == set(logs.FIELDS)
    got = line(**GOOD)
    assert {k: got[k] for k in GOOD} == GOOD and "dropped" not in got


HOSTILE = {
    "sentence": "Nobody edited this photo.", "new_line": "ok\nERROR forged", "return": "ok\rforged", "escape": "ok\x1b[31mred",
    "separator": "ok\u2028forged", "nul": "ok\x00", "overlong": "a" * 10_000, "emoji": "\U0001f600", "surrogate": "\ud800",
    "path": "/home/me/secret.jpg", "windows_path": "C:\\Users\\me\\secret.jpg", "key": "gsk_" + "A1b2" * 10, "lower_case_key": "kq8z3n5c7v2b9m4x6", "address": "https://x/?k=1",
    "json": '{"a": 1}', "bytes": b"\xff\xd8", "list": ["a"], "dict": {"a": 1}, "none": None, "object": object(), "nan": float("nan"),
    "infinite": float("inf"), "huge": 10**400, "case_id": CASE, "case_id_in_a_route": f"/api/v1/investigations/{CASE}",
    "upper_case_id": CASE.upper(), "trailing_new_line": "queue_full\n"}


@pytest.mark.parametrize("field", sorted(logs.FIELDS))
@pytest.mark.parametrize("name", HOSTILE)
def test_no_field_takes_a_value_of_another_form(field, name):
    got = line(**{field: HOSTILE[name]})
    assert field not in got and got["dropped"] == 1


def test_unknown_fields_and_odd_objects_are_dropped():
    class Odd:
        def __eq__(self, other):
            raise RuntimeError(SECRET)

        __hash__ = None
        __repr__ = __str__ = lambda self: SECRET

    got = line(claim=SECRET, statement=SECRET, code=Odd(), method=Odd(), status=Odd())
    assert got["dropped"] == 5 and SECRET not in json.dumps(got)


def test_free_text_is_withheld_and_the_place_is_named():
    for got in (line(f"Failed for {SECRET}"), line("failed: %s", SECRET), line("tool_failed", SECRET), line(SECRET.encode()),
                line({"claim": SECRET})):
        assert got["event"] == "message_withheld" and got["line"] == 7 and SECRET not in json.dumps(got)


def test_other_libraries_cannot_say_anything():
    got = line(f"Request options: {SECRET}", name="openai._base_client")
    assert got["event"] == "library_message" and got["logger"] == "openai._base_client" and SECRET not in json.dumps(got)
    assert line("x", name=f"evil\n{SECRET}")["logger"] == "unknown"
    assert line("x", name="apparently.ours", code="timeout").get("code") is None, "only app.* is ours"


def test_the_web_server_may_say_that_it_runs_and_nothing_else():
    say = lambda text, *args, **more: line(text, *args, name="uvicorn.error", level=logging.INFO, **more)  # noqa: E731
    running = say("Uvicorn running on %s://%s:%d (Press CTRL+C to quit)", "http", "127.0.0.1", 8000)
    assert running["message"] == "Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)"
    for text in (f"Shutting down {SECRET}", f"Shutting down\n{SECRET}", f'1.2.3.4 - "WebSocket /{SECRET}" 403',
                 f"Uvicorn running on http://{SECRET} x (Press CTRL+C to quit)"):
        assert SECRET not in json.dumps(say(text))


def test_exceptions_show_types_and_places_only():
    class Weird(Exception):
        def __str__(self):
            raise RuntimeError("even printing it fails")

    try:
        try:
            raise ValueError(SECRET)
        except ValueError as exc:
            raise Weird(SECRET) from exc
    except Weird as exc:
        exc.add_note(SECRET)
        got = line(exc=exc)
    outer, inner = got["exception"]
    assert outer["type"].endswith("Weird") or outer["type"] == "unknown"
    assert inner["type"] == "ValueError" and "test_logs:test_exceptions_show_types_and_places_only:" in inner["at"][0]
    assert SECRET not in json.dumps(got) and "/" not in json.dumps(got["exception"])


def test_a_very_long_or_endless_chain_of_exceptions_ends():
    first = ValueError("x")
    second = ValueError("y")
    first.__context__, second.__context__ = second, first
    assert len(line(exc=first)["exception"]) == 3

    def deep(n):
        if n:
            deep(n - 1)
        raise KeyError(SECRET)

    try:
        deep(300)
    except KeyError as exc:
        assert len(line(exc=exc)["exception"][0]["at"]) <= 6


def test_a_case_reference_is_stable_and_is_not_the_id():
    ref = logs.case_ref(CASE)
    assert ref == logs.case_ref(CASE) != logs.case_ref("case-" + "ac" * 16)
    assert len(ref) == 12 and ref not in CASE


def test_the_context_reaches_every_line_and_ends():
    with logs.context(case="0" * 12):
        with logs.context(request="1" * 12):
            assert (line()["case"], line()["request"]) == ("0" * 12, "1" * 12)
        assert "request" not in line()
        seen = []
        other = threading.Thread(target=lambda: seen.append(line()))
        other.start()
        other.join()
    assert "case" not in line()


# ── Nothing else in the code may print or log ────────────────────────

COMMANDS = {"app.tools.approve"}  # a command for the developer's own terminal
SETUP = {"app.core.logs"}


@pytest.mark.parametrize("name", sorted(set(MODULES) - COMMANDS - SETUP))
def test_the_code_logs_only_named_events_and_fields(name):
    tree = ast.parse(MODULES[name].read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        where, function = f"{name}:{node.lineno}", ast.unparse(node.func)
        assert function not in {"print", "sys.stdout.write", "sys.stderr.write", "warnings.warn", "traceback.print_exc",
                                "logging.basicConfig", "logging.info", "logging.warning", "logging.error"}, where
        if not function.startswith("logger."):
            continue
        assert function.removeprefix("logger.") in {"debug", "info", "warning", "error", "exception", "log"}, where
        args = node.args[1:] if function == "logger.log" else node.args
        assert len(args) == 1 and isinstance(args[0], ast.Constant) and logs._code(args[0].value), f"{where}: name the event"
        for keyword in node.keywords:
            assert keyword.arg == "extra", where
            if ast.unparse(keyword.value) == "dict(fields)" and name == "app.api.request_log":
                continue  # built a few lines above, and tested with real requests
            assert isinstance(keyword.value, ast.Dict), where
            for key, value in zip(keyword.value.keys, keyword.value.values, strict=True):
                assert isinstance(key, ast.Constant) and key.value in logs.FIELDS, f"{where}: {ast.unparse(key)}"
                inner = {type(n) for n in ast.walk(value)}
                calls = {ast.unparse(n.func) for n in ast.walk(value) if isinstance(n, ast.Call)}
                assert ast.JoinedStr not in inner and not calls & {"repr", "json.dumps", "format"}, where
                assert "str" not in calls or name == "app.investigation.loop", where  # there it is only the name of a type


def test_the_removed_prints_did_not_come_back():
    for name in MODULES:
        text = MODULES[name].read_text(encoding="utf-8")
        assert not [t for t in ("RAW OUTPUT", "fully rendered", "RAW RESPONSE", "body_preview") if t in text], name


# ── The file ─────────────────────────────────────────────────────────


@pytest.fixture
def small(monkeypatch):
    monkeypatch.setattr(logs, "MAX_FILE_BYTES", 1000)
    monkeypatch.setattr(logs, "RETRY_SECONDS", 0)


def total(folder):
    return sum(p.stat().st_size for p in folder.glob("*.jsonl"))


def numbers(folder):
    """All numbers in the log files. Fails if a line is broken."""
    return [json.loads(text)["n"] for p in sorted(folder.glob("app*.jsonl"), key=lambda p: (p.name == "app.jsonl", p.name))
            for text in p.read_text().splitlines()]


def test_the_agreed_limit():
    assert (logs.MAX_FILE_BYTES, logs.MAX_FILES) == (5 * 1024 * 1024, 4)


def test_four_files_at_most_and_the_newest_lines_stay(tmp_path, small):
    (tmp_path / "audit_chain.jsonl").write_bytes(b"keep")
    (tmp_path / "app-notes.jsonl").write_bytes(b"")
    file = logs.LogFile(tmp_path)
    for n in range(2000):
        file.write(b'{"n":%d}\n' % n)
        assert len([p for p in tmp_path.glob("app*.jsonl") if p.name != "app-notes.jsonl"]) <= 4
    file.close()
    assert total(tmp_path) <= 4000 + 4
    got = numbers(tmp_path)
    assert got == list(range(got[0], 2000)) and len(got) > 250, "without a gap"
    assert (tmp_path / "audit_chain.jsonl").read_bytes() == b"keep" and (tmp_path / "app-notes.jsonl").exists()


def test_a_restart_continues_the_file_within_the_limit(tmp_path, small):
    for start in range(0, 300, 10):
        file = logs.LogFile(tmp_path)
        for n in range(start, start + 10):
            file.write(b'{"n":%d}\n' % n)
        file.close()
    assert total(tmp_path) <= 4000 and numbers(tmp_path)[-1] == 299


def contents(folder):
    return {p.name: p.read_bytes() for p in folder.glob("app*.jsonl")}


def fill(file):
    """Four full files: the next line needs a new one. Returns the number of that line."""
    n = 0
    while len(contents(file.path.parent)) < 4 or file._size + 20 <= logs.MAX_FILE_BYTES:
        file.write(b'{"n":%d}\n' % n)
        n += 1
    return n


def held(*args, **options):
    """Windows refuses to rename or delete a file that another program has open."""
    raise PermissionError(13, SECRET)


LONG = b'{"n":-1,"fill":"%s"}\n' % (b"x" * 40)


def test_a_failed_rename_deletes_and_changes_nothing(tmp_path, small, monkeypatch):
    file = logs.LogFile(tmp_path)
    n = fill(file)
    before = contents(tmp_path)
    assert len(before) == 4
    with monkeypatch.context() as patch:
        patch.setattr(logs.os, "replace", held)
        for _ in range(50):
            with pytest.raises(PermissionError):
                file.write(LONG)
            assert contents(tmp_path) == before, "every older file is still there, byte for byte"
    file.close()

    again = logs.LogFile(tmp_path)  # also after a restart in between
    with monkeypatch.context() as patch:
        patch.setattr(logs.os, "replace", held)
        with pytest.raises(PermissionError):
            again.write(LONG)
        assert contents(tmp_path) == before
    again.write(b'{"n":%d,"fill":"%s"}\n' % (n, b"x" * 40))
    again.close()
    after = contents(tmp_path)
    oldest = min(name for name in before if name != "app.jsonl")
    assert len(after) == 4 and numbers(tmp_path)[-1] == n
    assert sorted(after.values()) == sorted([v for k, v in before.items() if k != oldest] + [after["app.jsonl"]]), "only the oldest went"


def test_the_oldest_file_goes_only_after_the_rename_worked(tmp_path, small, monkeypatch):
    file = logs.LogFile(tmp_path)
    fill(file)
    steps, replace, unlink = [], logs.os.replace, logs.Path.unlink

    def noting_replace(*args):
        replace(*args)
        steps.append(("renamed", len(contents(tmp_path))))

    def noting_unlink(path, *args, **options):
        unlink(path, *args, **options)
        steps.append(("deleted", len(contents(tmp_path))))

    monkeypatch.setattr(logs.os, "replace", noting_replace)
    monkeypatch.setattr(logs.Path, "unlink", noting_unlink)
    file.write(LONG)
    file.close()
    assert steps == [("renamed", 4), ("deleted", 3)], "and there are never more than four"


def test_a_failed_delete_keeps_every_line_and_the_limit(tmp_path, small, monkeypatch):
    file = logs.LogFile(tmp_path)
    fill(file)
    before = contents(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(logs.Path, "unlink", held)
        for _ in range(50):
            with pytest.raises(PermissionError):
                file.write(LONG)
            now = contents(tmp_path)
            assert sorted(now.values()) == sorted(before.values()) and len(now) == 4, "renamed, but nothing lost or added"
    file.write(LONG)
    file.close()
    assert len(contents(tmp_path)) == 4 and contents(tmp_path)["app.jsonl"] == LONG


@pytest.mark.parametrize("clock", ["stands_still", "runs_backwards"])
def test_the_clock_cannot_make_a_rotation_overwrite_or_drop_newer_lines(tmp_path, small, monkeypatch, clock):
    from datetime import datetime, timedelta

    now = [datetime(2027, 1, 2, 12, tzinfo=logs.UTC)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            if clock == "runs_backwards":
                now[0] -= timedelta(hours=1)
            return now[0]

    monkeypatch.setattr(logs, "datetime", Clock)
    file = logs.LogFile(tmp_path)
    for n in range(1000):
        file.write(b'{"n":%d}\n' % n)
    file.close()
    got = numbers(tmp_path)
    assert len(contents(tmp_path)) == 4 and got == list(range(got[0], 1000)) and len(got) > 250


def test_a_file_name_with_an_impossible_date_does_not_stop_the_log(tmp_path, small):
    (tmp_path / "app-20279999T999999999999Z.jsonl").write_bytes(b'{"n":0}\n')
    file = logs.LogFile(tmp_path)
    for n in range(1000):
        file.write(b'{"n":%d}\n' % n)
    file.close()
    assert len(contents(tmp_path)) <= 4 and contents(tmp_path)["app.jsonl"].endswith(b'{"n":999}\n')


@pytest.mark.skipif(sys.platform != "win32", reason="Only Windows refuses to rename or delete an open file")
@pytest.mark.parametrize("which", ["app.jsonl", "oldest"])
def test_a_file_that_another_program_really_holds_open(tmp_path, small, which):
    file = logs.LogFile(tmp_path)
    fill(file)
    before = contents(tmp_path)
    name = which if which == "app.jsonl" else min(k for k in before if k != "app.jsonl")
    with open(tmp_path / name, "rb"):
        for _ in range(5):
            with pytest.raises(PermissionError):
                file.write(LONG)
            assert sorted(contents(tmp_path).values()) == sorted(before.values())
    file.write(LONG)
    file.close()
    assert len(contents(tmp_path)) == 4 and contents(tmp_path)["app.jsonl"] == LONG


@pytest.mark.parametrize("partly", [False, True])
def test_a_full_disk_leaves_only_whole_lines(tmp_path, small, partly):
    file = logs.LogFile(tmp_path)
    file.write(b'{"n":1}\n')
    real = file._file

    class Full:
        def write(self, data):
            if partly:
                return real.write(data[:4])
            raise OSError(28, "No space left on device")

        truncate, close = real.truncate, real.close

    file._file = Full()
    with pytest.raises(OSError):
        file.write(b'{"n":2}\n')
    file.write(b'{"n":3}\n')
    file.close()
    assert numbers(tmp_path) == [1, 3]


def test_a_second_backend_does_not_touch_the_file(tmp_path):
    first = logs.LogFile(tmp_path)
    with pytest.raises(logs.LogFileInUse):
        logs.LogFile(tmp_path)
    with logs.log_file(tmp_path) as used:
        assert used is False
    first.write(b"{}\n")
    first.close()
    logs.LogFile(tmp_path).close()


def test_a_folder_that_cannot_be_used_is_no_reason_to_stop(tmp_path):
    (tmp_path / "file").write_text("x")
    with logs.log_file(tmp_path / "file" / "logs") as used:
        assert used is False


# ── Writing never gets in the way ────────────────────────────────────


@pytest.fixture
def handler():
    """A handler of its own, so that the tests do not touch the one of the app."""
    made = logs.SafeHandler()
    yield made
    for sink in made.sinks.values():
        sink.end(1)


def emit(handler, count=1, msg="tool_failed"):
    for _ in range(count):
        handler.handle(logging.LogRecord("app.x", logging.WARNING, "", 0, msg, (), None))


def test_lost_lines_are_counted_and_reported_when_it_works_again(handler, capsys):
    got, broken = [], [True]

    def write(data):
        if broken[0]:
            raise OSError(28, SECRET)
        got.append(data)

    handler.sinks["x"] = sink = logs._Sink(write, "x")
    emit(handler, 5)
    assert sink.flush(5)
    broken[0] = False
    emit(handler)
    assert sink.flush(5)
    first, second = [json.loads(x) for x in b"".join(got).splitlines()]
    assert (first["event"], first["count"], second["event"]) == ("log_lines_lost", 5, "tool_failed")
    assert capsys.readouterr() == ("", ""), "Python's own handler would print the arguments here"


def test_a_blocked_output_holds_up_nobody_and_memory_stays_bounded(handler, monkeypatch):
    monkeypatch.setattr(logs, "LINES_A_MINUTE", 10**9)
    go_on, written = threading.Event(), []
    handler.sinks["frozen"] = frozen = logs._Sink(lambda data: go_on.wait(30), "frozen")
    handler.sinks["fine"] = fine = logs._Sink(written.append, "fine")
    tracemalloc.start()
    started = time.monotonic()
    emit(handler, 20_000)
    assert time.monotonic() - started < 15
    assert tracemalloc.get_traced_memory()[0] < 20_000_000
    tracemalloc.stop()
    assert frozen._lines.qsize() <= logs.QUEUE_LINES and frozen._lost > 15_000
    assert frozen.flush(0.05) is False and fine.flush(10) and written, "the other output goes on"
    go_on.set()


def test_one_event_cannot_flood_the_log(handler, monkeypatch):
    written, minute = [], [600.0]
    handler.sinks["x"] = sink = logs._Sink(written.append, "x")
    with monkeypatch.context() as patch:
        patch.setattr(logs.time, "monotonic", lambda: minute[0])
        emit(handler, 250)
        emit(handler, 250)
        emit(handler, 1, "case_failed")
        minute[0] += 60
        emit(handler)
    while sink._lines.unfinished_tasks:
        time.sleep(0.01)
    got = [json.loads(x) for data in written for x in data.splitlines()]
    assert [x["event"] for x in got].count("tool_failed") == logs.LINES_A_MINUTE + 1
    assert "case_failed" in [x["event"] for x in got]
    assert [(x["count"], x["code"]) for x in got if x["event"] == "lines_left_out"] == [(200, "tool_failed")]


def test_a_record_that_breaks_everything_is_only_counted(handler, monkeypatch, capsys):
    handler.sinks["x"] = sink = logs._Sink(lambda data: None, "x")
    monkeypatch.setattr(logs, "to_line", lambda record: 1 / 0)
    emit(handler)
    assert sink._lost == 1 and capsys.readouterr() == ("", "")


@pytest.mark.parametrize("output", ["closed", "missing", "failing"])
def test_without_a_console_the_app_goes_on(monkeypatch, output):
    class Failing:
        def write(self, text):
            raise OSError(5, SECRET)

    closed = open(os.devnull, "w")
    closed.close()
    monkeypatch.setattr(sys, "stdout", {"closed": closed, "missing": None, "failing": Failing()}[output])
    sink = logs._Sink(logs._write_console, "x")
    sink.put("{}")
    assert sink.end(5) and sink._lost == (output != "missing")


def test_queue_is_what_it_says():
    assert isinstance(logs._Sink(lambda data: None, "x")._lines, queue.Queue) and logs.QUEUE_LINES <= 1000


SETUP_CODE = """
import logging, sys, warnings
logging.getLogger("noisy").addHandler(logging.StreamHandler())       # a library with an output of its own
logging.basicConfig(level=1)                                          # and one that opens everything
logging.getLogger("openai").setLevel(logging.DEBUG)
from app.core import logs
logs.install(sys.argv[1]); logs.install(sys.argv[1])
S = "PLANTED-SECRET-7c1f"
logging.getLogger("noisy").error(S); logging.getLogger("openai").debug(S); logging.getLogger("new.one").warning(S)
logging.getLogger("new.one").info(S); logging.error(S); warnings.warn(S)
logging.getLogger("uvicorn.access").info('%s "%s %s"', "127.0.0.1", "GET", "/" + S)
logging.getLogger("app.x").debug("debug_event"); logging.getLogger("app.x").info("info_event")
logging.getLogger("app.x").error("error_event", extra={"code": S})
"""


@pytest.mark.parametrize("level, events", [
    ("INFO", {"info_event", "error_event"}), ("debug", {"debug_event", "info_event", "error_event"}), ("ERROR", {"error_event"}),
    ("nonsense", {"info_event", "error_event"})])
@pytest.mark.parametrize("encoding", ["utf-8", "cp1252", "cp437", "ascii"])
def test_one_way_out_for_everything(level, events, encoding):
    env = os.environ | {"PYTHONIOENCODING": encoding, "PYTHONUTF8": "0"}
    out = subprocess.run([sys.executable, "-c", SETUP_CODE, level], cwd=BACKEND, env=env, capture_output=True, timeout=60)
    assert out.returncode == 0 and out.stderr == b"" and SECRET.encode() not in out.stdout
    got = [json.loads(x) for x in out.stdout.splitlines()]
    assert {x["event"] for x in got} - {"library_message"} == events, "each once, and nothing lost at the end"
    assert len([x for x in got if x["event"] == "error_event"]) == 1
    assert len([x for x in got if x["logger"] == "new.one"]) == 1, "libraries only from WARNING on, whatever our level is"


def test_importing_the_app_writes_no_file(tmp_path):
    env = os.environ | {"LOG_DIR": str(tmp_path / "logs"), "LOG_TO_FILE": "true"}
    subprocess.run([sys.executable, "-c", "import app.api"], cwd=BACKEND, env=env, check=True, capture_output=True, timeout=120)
    assert not Path(tmp_path / "logs").exists()
