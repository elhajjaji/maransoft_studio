"""Entry point: API + web interface."""

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from {{package_name}} import __version__
from {{package_name}}.api.health import router as health_router
from {{package_name}}.api.subjects import router as subjects_router
from {{package_name}}.config import get_settings
from {{package_name}}.services.subjects import (
    SubjectNotFoundError,
    SubjectService,
    seed_demo_data,
)
from {{package_name}}.web_cache import RevalidatedStaticFiles

STATIC_DIR = Path(__file__).parent / "web" / "static"


async def _not_found(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)
    app = FastAPI(title=settings.app_name, version=__version__)

    service = SubjectService()
    if settings.demo_data:
        seed_demo_data(service)
    app.state.subjects = service

    app.add_exception_handler(SubjectNotFoundError, _not_found)
    app.include_router(health_router)
    app.include_router(subjects_router)
    # Mounted last: the /api and /health routes keep priority.
    app.mount("/", RevalidatedStaticFiles(directory=STATIC_DIR, html=True), name="web")
    return app


app = create_app()
