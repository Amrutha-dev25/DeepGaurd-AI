"""Short-lived identifiers that let a model refer to an upload without a file path.

A prompt contains only the identifier. Tools look the path up here, so a model
cannot learn where files are stored, or ask a tool to open any other file.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

_paths: dict[str, str] = {}


@contextmanager
def media_reference(file_path: str) -> Iterator[str]:
    """Register one file, and forget it when the block ends."""
    media_id = f"media-{uuid4().hex}"
    _paths[media_id] = file_path
    try:
        yield media_id
    finally:
        _paths.pop(media_id, None)


def resolve_media(media_id: object) -> str | None:
    """The path behind an active identifier, or None for anything else."""
    return _paths.get(media_id) if isinstance(media_id, str) else None
