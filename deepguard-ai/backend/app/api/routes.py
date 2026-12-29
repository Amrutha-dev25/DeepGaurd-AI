"""HTTP routes. No analysis logic: work is handed to app.investigator.pipeline."""

import shutil
import traceback
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.api.responses import build_analysis_response
from app.api.uploads import (
    ALLOWED_MIME_TYPES,
    SUPPORTED_FORMATS_MSG,
    UPLOAD_DIR,
    detect_mime,
    is_valid_media,
)
from app.investigator.pipeline import run_pipeline
from app.llm.provider_factory import runtime_status
from app.media.injection import check_user_input
from app.media.validation import (
    validate_extension,
    validate_file_size,
    validate_path_traversal,
)

limiter = Limiter(key_func=get_remote_address)
router = APIRouter()


@router.get("/")
async def root():
    return {"message": "DeepGuard AI API is running", "version": "3.0.0"}


@router.get("/health")
async def health_check():
    return {"status": "ok"}


@router.get("/health/ready")
async def health_ready():
    return {"status": "ready", **runtime_status()}


# Cloud Run standard probe endpoints (alias for /health)
@router.get("/livez")
async def livez():
    return {"status": "ok"}


@router.get("/readyz")
async def readyz():
    return {"status": "ready", **runtime_status()}


@router.post("/api/analyze")
@limiter.limit("20/minute")
async def analyze(request: Request, file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file uploaded.")

    # ── Guardrails: validate filename ──────────────────────────
    filename = file.filename

    ext_check = validate_extension(filename)
    if not ext_check.valid:
        raise HTTPException(status_code=400, detail=ext_check.error)

    trav_check = validate_path_traversal(filename)
    if not trav_check.valid:
        raise HTTPException(status_code=400, detail=trav_check.error)

    # ── Guardrails: check user input for injection ─────────────
    inj_check = check_user_input(filename)
    if inj_check.get("blocked"):
        raise HTTPException(status_code=400, detail=inj_check.get("reason"))

    # ── Save upload ────────────────────────────────────────────
    file_location = UPLOAD_DIR / Path(filename).name
    try:
        with open(file_location, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to save file: {exc}") from exc
    finally:
        await file.close()

    # ── Guardrails: file size check ────────────────────────────
    file_bytes = b""
    try:
        file_bytes = file_location.read_bytes()
    except Exception as exc:
        file_location.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Failed to read file: {exc}") from exc

    size_check = validate_file_size(len(file_bytes))
    if not size_check.valid:
        file_location.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=size_check.error)

    # ── MIME detection ─────────────────────────────────────────
    mime = detect_mime(file_location, file.content_type)
    if not mime:
        file_location.unlink(missing_ok=True)
        raise HTTPException(status_code=415, detail=f"Could not determine file type. Supported: {SUPPORTED_FORMATS_MSG}.")
    if mime not in ALLOWED_MIME_TYPES:
        file_location.unlink(missing_ok=True)
        raise HTTPException(status_code=415, detail=f"Unsupported format '{mime}'. Allowed: {SUPPORTED_FORMATS_MSG}.")

    # ── Integrity check ────────────────────────────────────────
    if not is_valid_media(file_location, mime):
        file_location.unlink(missing_ok=True)
        raise HTTPException(status_code=415, detail="File is corrupted or not a valid media file.")

    # ── Run pipeline ──────────────────────────────────────────
    try:
        result = await run_pipeline(
            file_path=str(file_location),
            file_bytes=file_bytes,
            mime_type=mime,
            filename=filename,
        )
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Pipeline error: {exc}") from exc
    finally:
        try:
            file_location.unlink(missing_ok=True)
        except Exception:
            pass

    return build_analysis_response(result)
