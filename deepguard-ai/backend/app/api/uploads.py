"""Where uploads are stored, and how their type and integrity are checked."""

from pathlib import Path

from PIL import Image, UnidentifiedImageError

# app/uploads, the same folder as before the api package existed
UPLOAD_DIR = Path(__file__).resolve().parents[1] / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "video/mp4"}
SUPPORTED_FORMATS_MSG = "PNG, JPEG, WEBP, MP4"


def detect_mime(file_location: Path, content_type: str | None) -> str | None:
    # Priority 1: libmagic (magic bytes detection)
    magic_mime = None
    try:
        import magic
        magic_mime = magic.from_file(str(file_location), mime=True)
    except Exception:
        pass
    if magic_mime and magic_mime in ALLOWED_MIME_TYPES:
        return magic_mime

    # Priority 2: HTTP Content-Type header
    if content_type and content_type in ALLOWED_MIME_TYPES:
        return content_type

    # Priority 3: PIL image format detection
    try:
        with Image.open(file_location) as img:
            fmt = img.format
        _MAP = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
        m = _MAP.get(fmt)
        if m:
            return m
    except Exception:
        pass

    # Priority 4: Extension-based fallback
    ext = file_location.suffix.lower()
    _EXT_MAP = {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
        ".mp4": "video/mp4", ".webm": "video/webm",
        ".mov": "video/quicktime", ".avi": "video/x-msvideo",
    }
    return _EXT_MAP.get(ext)


def is_valid_media(file_location: Path, mime: str) -> bool:
    if mime.startswith("video/"):
        import cv2
        cap = cv2.VideoCapture(str(file_location))
        ok = cap.isOpened()
        cap.release()
        return ok
    try:
        with Image.open(file_location) as img:
            img.verify()
        return True
    except (UnidentifiedImageError, OSError):
        return False
