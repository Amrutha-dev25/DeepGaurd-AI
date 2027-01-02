"""Starts the real backend for the browser tests, with no way to spend API quota.

Offline mode is forced, and the audit log goes to a temporary folder. Run from backend/.
"""

import os
import pathlib
import sys
import tempfile

os.environ["OFFLINE_MODE"] = "true"
os.environ["INVESTIGATIONS_ENABLED"] = "false"  # would open your own stored cases
sys.path.insert(0, os.getcwd())

os.environ["LOG_DIR"] = tempfile.mkdtemp(prefix="deepguard-e2e-")  # before the settings are read

import uvicorn  # noqa: E402

from app.reporting import audit_service  # noqa: E402

_logs = pathlib.Path(tempfile.mkdtemp(prefix="deepguard-e2e-"))
audit_service._log_dir = lambda: _logs

if __name__ == "__main__":
    uvicorn.run("app.api:app", host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
