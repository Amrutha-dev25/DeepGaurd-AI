"""Where uploads are stored, and how they are written there."""

from pathlib import Path
from typing import IO
from uuid import uuid4

# app/uploads, the same folder as before the api package existed
UPLOAD_DIR = Path(__file__).resolve().parents[1] / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# frontend/tests/unit/uploadLimits.test.ts checks that the upload page allows the same types.
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "video/mp4"}
SUPPORTED_FORMATS_MSG = "PNG, JPEG, WEBP, MP4"

# The stored extension follows the content, because later steps choose image or
# video tools by extension.
EXTENSION_FOR = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "video/mp4": ".mp4"}

_CHUNK = 1024 * 1024


class UploadTooLarge(Exception):
    pass


def _create_new_file(extension: str) -> tuple[Path, IO[bytes]]:
    """Open a file that did not exist before. Mode "x" fails rather than overwrite."""
    for _ in range(5):
        path = UPLOAD_DIR / f"{uuid4().hex}{extension}"
        try:
            return path, open(path, "xb")
        except FileExistsError:
            continue
    raise OSError("no unused storage name was found")


def save_upload(source: IO[bytes], mime: str, max_bytes: int) -> Path:
    """Copy an upload into storage. Nothing is left behind if this fails."""
    path, target = _create_new_file(EXTENSION_FOR[mime])
    try:
        with target:
            written = 0
            while chunk := source.read(_CHUNK):
                written += len(chunk)
                if written > max_bytes:
                    raise UploadTooLarge
                target.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path
