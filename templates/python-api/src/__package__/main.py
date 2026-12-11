"""Point d'entrée : API + interface web."""

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from {{package_name}} import __version__
from {{package_name}}.api.health import router as health_router
from {{package_name}}.api.subjects import router as subjects_router
from {{package_name}}.config import get_settings
from {{package_name}}.services.subjects import (
    SubjectNotFoundError,
    SubjectService,
    seed_demo_data,
)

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
    # Monté en dernier : les routes /api et /health restent prioritaires.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="web")
    return app


app = create_app()
