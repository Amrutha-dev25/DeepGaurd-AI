"""File fingerprints: SHA-256 and perceptual hash."""

import hashlib
from pathlib import Path
from typing import Any

import imagehash
from PIL import Image

from app.media.frames import VIDEO_EXTENSIONS


def _sha256(file_path: str) -> str:
    digest = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_hash(file_path: str) -> dict[str, Any]:
    """Hashes for the forensic context. Says why a perceptual hash is missing."""
    sha_hex = _sha256(file_path)
    if Path(file_path).suffix.lower() in VIDEO_EXTENSIONS:
        phash_val = "n/a (video)"
    else:
        try:
            phash_val = str(imagehash.phash(Image.open(file_path)))
        except Exception:
            phash_val = "error"
    return {"sha256": sha_hex, "phash": phash_val, "evidence": f"SHA-256: {sha_hex[:16]}...  pHash: {phash_val}"}


def compute_hashes(file_path: str) -> dict[str, str]:
    """Hashes for the image pipeline. A missing perceptual hash is an empty string."""
    phash = ""
    try:
        phash = str(imagehash.phash(Image.open(file_path)))
    except Exception:
        pass
    return {"sha256": _sha256(file_path), "phash": phash}
