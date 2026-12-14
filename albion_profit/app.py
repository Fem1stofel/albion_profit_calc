"""FastAPI application factory."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from albion_profit.config import BASE_DIR, get_settings
from albion_profit.db import close_pool, init_pool
from albion_profit.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        from init_db import init_database

        init_database(auto_create=True)
    except Exception as e:
        print(f"[!] Предупреждение при автоинициализации БД: {e}")

    try:
        init_pool()
    except Exception as e:
        print(f"[!] Не удалось инициализировать пул БД: {e}")

    try:
        from albion_profit import scan as scan_service

        scan_service.restore_progress_from_db()
    except Exception as e:
        print(f"[!] Не удалось восстановить прогресс скана из БД: {e}")

    yield

    try:
        from albion_profit import scan as scan_service

        scan_service.request_stop()
    except Exception:
        pass
    close_pool()


def create_app() -> FastAPI:
    app = FastAPI(title="Albion Profit Calculator", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router, prefix="/api")

    assets_path = BASE_DIR / "assets"
    if assets_path.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_path)), name="assets")

    @app.get("/", include_in_schema=False)
    async def serve_index():
        index_path = BASE_DIR / "index.html"
        if index_path.exists():
            return FileResponse(str(index_path))
        return {"message": "Albion Profit Calculator API is running. See /docs"}

    return app


app = create_app()
