"""Comprehensive file validation — runs before any agent.

Checks: extension, MIME type, magic bytes, file size, empty file, corruption,
malware signatures, path traversal, and zip bomb detection.
"""

import io
import warnings
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

import cv2
from PIL import Image

from app.core.config import settings
from app.media.frames import VIDEO_EXTENSIONS

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

# ── Executable / script magic bytes ────────────────────────────────────
_EXEC_MAGIC_PREFIXES = {
    b"MZ",                    # PE (Windows executable)
    b"\x7fELF",               # ELF (Linux executable)
    b"#!",                    # shebang script
    b"\xca\xfe\xba\xbe",      # Java class
    b"\xcf\xfa\xed\xfe",      # Mach-O (old)
    b"\xce\xfa\xed\xfe",      # Mach-O (new)
}

# ── Suspicious MIME types that should never be uploaded ─────────────────
_BLOCKED_MIME_TYPES = {
    "application/x-executable",
    "application/x-msdownload",
    "application/x-msdos-program",
    "application/x-sh",
    "application/x-bat",
    "application/x-python-code",
    "application/x-java-applet",
    "application/x-shellscript",
    "application/vnd.microsoft.portable-executable",
}

# ── Suspicious filename patterns ───────────────────────────────────────
_SUSPICIOUS_EXTENSIONS = {
    ".exe", ".com", ".bat", ".cmd", ".sh", ".ps1", ".vbs",
    ".js", ".jse", ".vbe", ".wsf", ".wsh", ".scr", ".pif",
    ".hta", ".msi", ".msp", ".reg", ".py", ".pl", ".rb",
}

# ── Path traversal patterns ────────────────────────────────────────────
_TRAVERSAL_PATTERNS = ["..", "~", "//", "\\\\"]


UNREADABLE = "File is corrupted or not a valid media file."

# A stored file gets its extension from its content, because later steps choose image
# or video tools by extension.
EXTENSION_FOR = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "video/mp4": ".mp4"}

# ftyp brands that mean a still image (HEIC, AVIF), not a video
_STILL_IMAGE_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1", b"avif", b"avis"}


def detect_media_type(header: bytes) -> str | None:
    """The type according to the first bytes of the content, or None if unsupported.

    The file name and the Content-Type header are chosen by the sender, so
    neither is used, not even as a fallback.
    """
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "image/webp"
    if header[4:8] == b"ftyp" and header[8:12] not in _STILL_IMAGE_BRANDS:
        return "video/mp4"
    return None


class ValidationResult:
    def __init__(self, valid: bool, error: str | None = None, details: dict[str, Any] | None = None):
        self.valid = valid
        self.error = error
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"valid": self.valid, "error": self.error, "details": self.details}


def validate_extension(filename: str) -> ValidationResult:
    ext = Path(filename).suffix.lower()
    if ext in _SUSPICIOUS_EXTENSIONS:
        return ValidationResult(False, f"Blocked file extension: {ext}")
    return ValidationResult(True)


def validate_path_traversal(filename: str) -> ValidationResult:
    for pattern in _TRAVERSAL_PATTERNS:
        if pattern in filename:
            return ValidationResult(False, f"Path traversal detected: {pattern}")
    return ValidationResult(True)


def validate_file_size(file_size: int) -> ValidationResult:
    max_bytes = settings.max_file_size_mb * 1024 * 1024
    if file_size == 0:
        return ValidationResult(False, "File is empty (0 bytes).")
    if file_size > max_bytes:
        return ValidationResult(False, f"File exceeds {settings.max_file_size_mb} MB limit.")
    return ValidationResult(True)


def validate_magic_bytes(file_bytes: bytes) -> ValidationResult:
    if len(file_bytes) < 4:
        return ValidationResult(True)
    for prefix in _EXEC_MAGIC_PREFIXES:
        if file_bytes[:len(prefix)] == prefix:
            return ValidationResult(False, f"Executable/script magic bytes detected: {prefix[:4].hex()}")
    return ValidationResult(True)


def _is_zip_bomb(file_bytes: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
            total_ratio = 0
            file_count = 0
            for info in zf.infolist():
                if info.file_size > 0 and info.compress_size > 0:
                    ratio = info.file_size / info.compress_size
                    total_ratio += ratio
                    file_count += 1
            if file_count > 0 and (total_ratio / file_count) > 100:
                return True
    except Exception:
        pass
    return False


def validate_not_zip_bomb(file_bytes: bytes) -> ValidationResult:
    if _is_zip_bomb(file_bytes):
        return ValidationResult(False, "Zip bomb detected.")
    return ValidationResult(True)


def validate_mime_type(mime: str) -> ValidationResult:
    if mime in _BLOCKED_MIME_TYPES:
        return ValidationResult(False, f"Blocked MIME type: {mime}")
    allowed = settings.allowed_mime_types
    if allowed and mime not in allowed:
        return ValidationResult(False, f"Unsupported MIME type: {mime}. Allowed: {allowed}")
    return ValidationResult(True)


def validate_declared_type(file_bytes: bytes, mime: str | None) -> ValidationResult:
    """The type must be allowed, and must be what the content really is."""
    if not mime or detect_media_type(file_bytes[:32]) != mime:
        return ValidationResult(False, UNREADABLE)
    return validate_mime_type(mime)


def validate_image_dimensions(source: str | Path | IO[bytes]) -> ValidationResult:
    """Refuse images that are too large to decode safely. Reads the header only.

    Call this for content already identified as an image. If the size cannot be
    read, the file is refused: an unknown size is never treated as a safe one.
    """
    limit = settings.max_image_megapixels
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(source) as img:
                width, height = img.size
    except Image.DecompressionBombError:
        return ValidationResult(False, f"Image is too large to analyse safely. The limit is {limit} megapixels.")
    except Exception:
        return ValidationResult(False, UNREADABLE)
    megapixels = width * height / 1_000_000
    if megapixels > limit:
        return ValidationResult(
            False,
            f"Image is too large to analyse safely: {width}x{height} is {megapixels:.0f} megapixels, "
            f"and the limit is {limit} megapixels.",
        )
    return ValidationResult(True)


def validate_image_integrity(file_bytes: bytes) -> ValidationResult:
    try:
        # verify() raises many types, including SyntaxError for a damaged PNG
        with Image.open(io.BytesIO(file_bytes)) as img:
            img.verify()
        return ValidationResult(True)
    except Exception:
        return ValidationResult(False, UNREADABLE)


def validate_video_integrity(file_path: str) -> ValidationResult:
    limit = settings.max_image_megapixels
    cap = None
    try:
        cap = cv2.VideoCapture(file_path)
        if not cap.isOpened():
            return ValidationResult(False, UNREADABLE)
        width, height = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    except Exception:
        return ValidationResult(False, UNREADABLE)
    finally:
        if cap is not None:
            cap.release()
    if not (width > 0 and height > 0):
        return ValidationResult(False, UNREADABLE)
    if width * height / 1_000_000 > limit:
        return ValidationResult(False, f"Video frames are too large to analyse safely. The limit is {limit} megapixels.")
    return ValidationResult(True)


def validate_file(file_bytes: bytes, filename: str, mime: str | None, file_path: str | None = None) -> ValidationResult:
    """Every check on one file. Anything that cannot be confirmed is refused."""
    # Cheap checks first. Later ones run only if the earlier ones passed.
    checks: list[Callable[[], ValidationResult]] = [
        lambda: validate_extension(filename),
        lambda: validate_path_traversal(filename),
        lambda: validate_file_size(len(file_bytes)),
        lambda: validate_magic_bytes(file_bytes),
        lambda: validate_not_zip_bomb(file_bytes),
        lambda: validate_declared_type(file_bytes, mime),
    ]
    if mime and mime.startswith("image/"):
        checks.append(lambda: validate_image_dimensions(io.BytesIO(file_bytes)))
        checks.append(lambda: validate_image_integrity(file_bytes))
    else:
        checks.append(lambda: validate_video_integrity(file_path) if file_path else ValidationResult(False, UNREADABLE))

    for check in checks:
        result = check()
        if not result.valid:
            return result
    return ValidationResult(True)


def validate_upload(file_path: str) -> dict[str, Any]:
    p = Path(file_path)
    if not p.exists():
        return {"valid": False, "error": "File does not exist."}
    if p.stat().st_size == 0:
        return {"valid": False, "error": "File is empty (0 bytes)."}
    ext = p.suffix.lower()
    if ext not in VIDEO_EXTENSIONS and ext not in _IMAGE_EXTENSIONS:
        return {"valid": False, "error": f"Unsupported file extension '{ext}'."}
    if ext in VIDEO_EXTENSIONS:
        cap = cv2.VideoCapture(file_path)
        if not cap.isOpened():
            cap.release()
            return {"valid": False, "error": "Video file is corrupted or unreadable."}
        cap.release()
    else:
        try:
            Image.open(file_path).verify()
        except Exception:
            # No exception text: it contains the server path, and models read this.
            return {"valid": False, "error": "Image file is corrupted."}
    size_mb = p.stat().st_size / (1024 * 1024)
    if size_mb > settings.max_file_size_mb:
        return {"valid": False, "error": f"File too large ({size_mb:.1f} MB; limit {settings.max_file_size_mb} MB)."}
    return {"valid": True}
