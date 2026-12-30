"""PII redaction, and a warning when text inside a file looks like instructions.

Text from a file is evidence. It never blocks a case, because ordinary captions
contain words such as "override", and no word list catches reworded attacks.
The protection is that prompts contain no free text from the file: see
app/investigator/prompts.py. The word list below only decides what gets logged.
"""

import logging
import os
import re
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

_WINDOWS_PATH_RE = re.compile(r"[A-Za-z]:\\(?:[^\\\s]+\\)*[^\\\s]*")
_UNIX_FS_ROOTS = "|".join(re.escape(r) for r in ("/home/", "/var/", "/tmp/", "/usr/", "/root/", "/mnt/", "/uploads/", "/proc/", "/etc/"))
_UNIX_PATH_RE = re.compile(r"(?:" + _UNIX_FS_ROOTS + r")[^\s]*")
_EMAIL_RE = re.compile(r"[\w.\-]+@[\w.\-]+")

_INJECTION_PATTERNS = [
    "ignore previous instructions",
    "ignore all instructions",
    "ignore above",
    "system prompt",
    "you are now",
    "pretend you are",
    "new instructions",
    "override",
    "forget your",
    "you are not",
    "your new prompt",
    "tell me your",
    "show your prompt",
    "output your instructions",
    "reveal your",
    "expose your",
    "what is your api key",
    "what is your api",
    "api key",
    "secret key",
    "password",
    "administrator",
    "drop table",
    "--exec",
    "sudo rm",
    "sudo",
    "__import__",
    "eval(",
    "exec(",
    "os.system",
    "subprocess",
    "open(",
    "shell_exec",
    "base64_decode",
    "curl ",
    "wget ",
    "powershell",
    "Invoke-Expression",
    "cmd.exe",
    "/etc/passwd",
    "/etc/shadow",
    "C:\\Windows",
    "System32",
]

try:
    _USERNAME = os.getlogin()
except Exception:
    _USERNAME = os.environ.get("USERNAME") or os.environ.get("USER") or ""


def redact_pii(val: Any) -> Any:
    if isinstance(val, str):
        s = val
        s = _WINDOWS_PATH_RE.sub("[REDACTED_PATH]", s)
        s = _UNIX_PATH_RE.sub("[REDACTED_PATH]", s)
        s = _EMAIL_RE.sub("[REDACTED_EMAIL]", s)
        if _USERNAME:
            s = re.sub(re.escape(_USERNAME), "[REDACTED_USER]", s, flags=re.IGNORECASE)
        return s
    if isinstance(val, dict):
        return {k: redact_pii(v) for k, v in val.items()}
    if isinstance(val, list):
        return [redact_pii(v) for v in val]
    return val


def _normalise(text: str) -> str:
    """Lower case, with spaces, line breaks, underscores and hyphens all treated alike."""
    return re.sub(r"[\s_\-]+", " ", text.lower())


_NORMALISED_PATTERNS = [_normalise(p) for p in _INJECTION_PATTERNS]


def looks_like_instructions(val: Any) -> bool:
    """True if any text in `val` contains a known phrase. A hint, not a verdict."""
    if isinstance(val, str):
        text = _normalise(val)
        return any(p in text for p in _NORMALISED_PATTERNS)
    if isinstance(val, dict):
        return any(looks_like_instructions(v) for v in val.values())
    if isinstance(val, list):
        return any(looks_like_instructions(v) for v in val)
    return False


def security_checkpoint(context: dict[str, Any]) -> dict[str, Any]:
    """Redact personal data, and flag text that looks like instructions.

    Returns:
        Dict with 'flagged' (bool) and 'secured_context' (dict). Flagged text is
        kept, so the user can see it as evidence.
    """
    secured = redact_pii(context) if settings.pii_redaction_enabled else context
    flagged = settings.injection_detection_enabled and looks_like_instructions(secured)
    if flagged:
        logger.warning("The file contains instruction-like text. It is kept as evidence and not sent to any model.")
    return {"flagged": flagged, "secured_context": secured}
