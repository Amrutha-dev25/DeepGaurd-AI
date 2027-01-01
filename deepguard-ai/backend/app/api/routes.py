"""HTTP routes. No analysis logic: work is handed to app.investigator.pipeline."""

import logging
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.api.responses import build_analysis_response
from app.api.uploads import (
    ALLOWED_MIME_TYPES,
    SUPPORTED_FORMATS_MSG,
    UploadTooLarge,
    save_upload,
)
from app.core.config import settings
from app.core.consent import InvalidConsent, parse_consent
from app.investigator.pipeline import run_pipeline
from app.llm.provider_factory import runtime_status
from app.media.injection import looks_like_instructions
from app.media.validation import (
    UNREADABLE,
    detect_media_type,
    validate_extension,
    validate_file,
    validate_file_size,
    validate_mime_type,
    validate_path_traversal,
)

logger = logging.getLogger(__name__)

limiter = Limiter(key_func=get_remote_address)
router = APIRouter()


def _internal_error(message: str) -> HTTPException:
    """Log the active exception, and give the user a reference instead of its text."""
    reference = uuid4().hex[:12]
    logger.exception("%s Reference %s", message, reference)
    return HTTPException(status_code=500, detail=f"{message} Reference: {reference}")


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
async def analyze(
    request: Request,
    file: UploadFile = File(...),
    external_services: list[str] = Form(default=[], description=(
        "Services that may receive data about this file, for example 'sightengine,groq'. Empty: none.")),
):
    try:
        consent = parse_consent(external_services)
    except InvalidConsent as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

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

    # File names are untrusted text. They are never sent to a model, so an odd
    # name is worth a log line but is no reason to refuse the file.
    if looks_like_instructions(filename):
        logger.warning("The uploaded file name contains instruction-like text.")

    # ── Identify the type from the content ─────────────────────
    header = await file.read(32)
    await file.seek(0)
    if not header:
        raise HTTPException(status_code=400, detail=validate_file_size(0).error)
    mime = detect_media_type(header)
    if not mime:
        # The claimed type only chooses the wording. The file is refused either way.
        claimed = file.content_type in ALLOWED_MIME_TYPES or filename.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".mp4"))
        if claimed:
            raise HTTPException(status_code=415, detail=UNREADABLE)
        raise HTTPException(status_code=415, detail=f"Could not determine file type. Supported: {SUPPORTED_FORMATS_MSG}.")
    if mime not in ALLOWED_MIME_TYPES or not validate_mime_type(mime).valid:
        raise HTTPException(status_code=415, detail=f"Unsupported format '{mime}'. Allowed: {SUPPORTED_FORMATS_MSG}.")

    # ── Save upload ────────────────────────────────────────────
    max_bytes = settings.max_file_size_mb * 1024 * 1024
    try:
        file_location = save_upload(file.file, mime, max_bytes)
    except UploadTooLarge as exc:
        raise HTTPException(status_code=400, detail=validate_file_size(max_bytes + 1).error) from exc
    except Exception as exc:
        raise _internal_error("The file could not be saved.") from exc
    finally:
        await file.close()

    try:
        # ── Check the content before anything decodes it ───────
        try:
            file_bytes = file_location.read_bytes()
        except Exception as exc:
            raise _internal_error("The file could not be read.") from exc
        check = validate_file(file_bytes, filename, mime, str(file_location))
        if not check.valid:
            raise HTTPException(status_code=415 if check.error == UNREADABLE else 400, detail=check.error)

        # ── Run pipeline ───────────────────────────────────────
        try:
            result = await run_pipeline(
                file_path=str(file_location),
                file_bytes=file_bytes,
                mime_type=mime,
                filename=filename,
                external_services=consent,
            )
        except Exception as exc:
            raise _internal_error("The analysis failed unexpectedly.") from exc
    finally:
        try:
            file_location.unlink(missing_ok=True)
        except OSError:
            logger.warning("An uploaded file could not be deleted from storage.")

    return build_analysis_response(result)
