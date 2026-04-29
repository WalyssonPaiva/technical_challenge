from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from app.api.routes.entities import router as entities_router
from app.api.routes.health import router as health_router
from app.api.routes.sync import router as sync_router
from app.core.logging import configure_logging


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="White Guy Challenge Backend", lifespan=lifespan)
    app.include_router(health_router)
    app.include_router(entities_router)
    app.include_router(sync_router, prefix="/api/v1")
    return app


app = create_app()


def run() -> None:
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
