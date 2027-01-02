"""Creates the FastAPI application: logging, CORS, local access, rate limiting, routes and the investigation service."""

import asyncio
import logging
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api import investigations
from app.api.local_only import LocalOnly, local_origins
from app.api.request_log import RequestLog
from app.api.routes import limiter, router
from app.api.upload_limit import UploadSizeLimit
from app.core import logs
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

logs.install(settings.log_level)


def _log_provider_status():
    """Log which providers are configured. Names only: keys are never logged."""
    status = runtime_status()
    logger.info("app_started", extra={"mode": status["mode"]})
    if not status["detection_available"]:
        # Uploads are measured but never judged. See "Offline and degraded mode" in README.md.
        logger.warning("no_detection_service")
    logger.info("detector", extra={"service": "sightengine", "usable": sightengine_usable()})
    for stage, models in stage_models().items():
        for model in models:
            logger.info("model", extra={"stage": stage, "model": model, "usable": model_problem(model) is None})
    for name in refused_endpoints():  # not the service's official address
        logger.warning("address_refused", extra={"setting": name})
    if not settings.offline_mode:
        for model in sorted({m for models in stage_models().values() for m in models}):
            if withdrawn_warning(model):  # set in .env, but the provider has removed it
                logger.warning("model_withdrawn", extra={"model": model})


@asynccontextmanager
async def lifespan(application: FastAPI):
    # Opened here and not on import, so that importing the app writes nothing.
    with logs.log_file(Path(settings.log_dir or logs.DEFAULT_DIR)) if settings.log_to_file else nullcontext():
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
app.add_middleware(RequestLog)  # the last one added is the first one reached
app.include_router(router)
app.include_router(investigations.router)
