"""Finds the JSON object inside a language model's reply."""

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


def _first_json_object(raw: str) -> dict[str, Any] | None:
    """Return the first balanced `{...}` that parses.

    Counting brackets avoids the greedy `.*` bug that spans from a stray `{`
    in reasoning text to the real closing `}`.
    """
    for i, ch in enumerate(raw):
        if ch != "{":
            continue
        depth = 0
        for j in range(i, len(raw)):
            c = raw[j]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(raw[i:j + 1])
                    except json.JSONDecodeError:
                        break  # this `{`..`}` didn't parse; try the next `{`
    return None


def extract_json(text: str) -> dict[str, Any] | None:
    """Extract JSON from an agent reply."""
    if not text or not text.strip():
        return None
    raw = text.strip()
    found = _first_json_object(raw)
    if found is None:
        logger.warning("reply_without_json", extra={"count": len(raw)})
    return found


def extract_supervisor_json(text: str) -> dict[str, Any] | None:
    """Extract JSON from a supervisor reply, preferring a ```json block."""
    if not text or not text.strip():
        logger.warning("supervisor_reply_empty")
        return None
    raw = text.strip()
    json_block = re.search(r"```(?:json)?\s*\n?(\{[\s\S]*?\n?\})\s*\n?```", raw)
    if json_block:
        try:
            return json.loads(json_block.group(1))
        except json.JSONDecodeError:
            pass
    found = _first_json_object(raw)
    if found is None:
        logger.warning("supervisor_reply_without_json", extra={"count": len(raw)})
    return found
