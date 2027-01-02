"""Creates the FastAPI application: logging, CORS, local access, rate limiting, routes and the investigation service."""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api import investigations
from app.api.local_only import LocalOnly, local_origins
from app.api.routes import limiter, router
from app.api.upload_limit import UploadSizeLimit
from app.core.config import settings
from app.llm.provider_factory import (
    model_problem,
    refused_endpoints,
    runtime_status,
    sightengine_usable,
    stage_models,
    withdrawn_warning,
)

logger = logging.getLogger(__name__)

_log_level = getattr(logging, settings.log_level.upper(), logging.INFO)
logging.basicConfig(level=_log_level, stream=sys.stdout, format="%(levelname)s:%(name)s:%(message)s")

# Suppress noisy third-party tracebacks at provider-failure granularity
# litellm prints full stack traces on API errors (429, 503, etc.)
for _lib in ("litellm", "LiteLLM"):
    logging.getLogger(_lib).setLevel(logging.CRITICAL)
# google_adk prints "Node execution failed with exception" + full traceback
# at ERROR level every time a provider call fails and the pipeline falls back
logging.getLogger("google_adk").setLevel(logging.CRITICAL)


def _log_provider_status():
    """Log which providers are configured. Names only: keys are never logged."""
    status = runtime_status()
    logger.info("DeepGuard AI starting in %s mode", status["mode"].upper())
    if not status["detection_available"]:
        logger.warning(
            "No detection service is available. Uploads will be measured but never judged "
            "real or fake. See 'Offline and degraded mode' in deepguard-ai/README.md."
        )
    logger.info("  sightengine: %s", "configured" if sightengine_usable() else "not available")
    for stage, models in stage_models().items():
        for model in models:
            logger.info("  %s: %s — %s", stage, model or "(empty)", model_problem(model) or "configured")
    for name in refused_endpoints():
        logger.warning("%s is not the service's official address. Requests to it are refused.", name)
    if not settings.offline_mode:
        for model in sorted({m for models in stage_models().values() for m in models}):
            reason = withdrawn_warning(model)
            if reason:
                logger.warning("Model '%s' is set in your configuration but was %s. Update .env.", model, reason)


@asynccontextmanager
async def lifespan(application: FastAPI):
    _log_provider_status()
    service = await asyncio.to_thread(investigations.start_service)
    application.state.investigations = service
    try:
        yield
    finally:
        application.state.investigations = None
        if service:
            await asyncio.to_thread(service.stop)  # paused, not cancelled: they continue after the next start


app = FastAPI(title="DeepGuard AI", version="3.0.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

origins = [
    "http://localhost:5173",
    "http://localhost:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:3000",
]
# Add production frontend domain from env (set to Vercel URL in Cloud Run)
if settings.frontend_url:
    origins.append(settings.frontend_url)
# CORS_ORIGINS can add extra origins (comma-separated)
if settings.cors_origins:
    for o in settings.cors_origins.split(","):
        o = o.strip()
        if o and o not in origins:
            origins.append(o)
# Added before CORS, so CORS wraps it and the browser can read the refusal.
app.add_middleware(
    UploadSizeLimit,
    max_file_bytes=settings.max_file_size_mb * 1024 * 1024,
    message=f"File exceeds {settings.max_file_size_mb} MB limit.",
)
# The investigation API is for this computer only, whatever origins are allowed above.
app.add_middleware(
    LocalOnly, origins=local_origins(origins), max_discarded_bytes=settings.max_file_size_mb * 1024 * 1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
app.include_router(investigations.router)
