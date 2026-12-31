"""Stands for libraries that take long to load. Used by the tests of the start limit.

In the tool process, importing this file takes a while: that is before a tool is called.
`probe` is intake's real check, after a slow start.
"""

import os
import time

START_SECONDS = 3

if os.environ.get("DEEPGUARD_TOOL_PROCESS"):  # not when the tests import this file
    time.sleep(START_SECONDS)
    from app.media.probe import probe  # noqa: F401


def ok(context):
    return {"observations": [{"values": {"started": True}}]}


def hangs(context):
    while True:
        time.sleep(1)
