"""HTTP layer. `app.api:app` is the entry point used by Uvicorn and Docker."""

from app.api.main import app

__all__ = ["app"]
