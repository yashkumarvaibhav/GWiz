from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from backend.config import get_settings
from backend.db import initialize_database
from backend.routes.auth import router as auth_router
from backend.routes.confirmations import router as confirmations_router
from backend.routes.health import router as health_router
from backend.routes.panels import router as panels_router
from backend.routes.memory import router as memory_router
from backend.routes.preferences import router as preferences_router
from backend.routes.sessions import router as sessions_router


settings = get_settings()
frontend_dist = Path(__file__).resolve().parent / "static"
reserved_prefixes = {"auth", "confirmations", "health", "panels", "preferences", "memory", "sessions"}


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(confirmations_router)
app.include_router(panels_router)
app.include_router(memory_router)
app.include_router(preferences_router)
app.include_router(sessions_router)


@app.get("/", response_model=None)
def root():
    if frontend_dist.exists():
        return FileResponse(frontend_dist / "index.html")

    return JSONResponse(
        {
            "name": settings.app_name,
            "frontend": settings.frontend_base_url,
            "status": "backend-ready",
        }
    )


@app.get("/{full_path:path}", response_model=None)
def spa_fallback(full_path: str):
    top_level = full_path.split("/", 1)[0]

    if top_level in reserved_prefixes:
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    if not frontend_dist.exists():
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    requested_path = frontend_dist / full_path
    if requested_path.exists() and requested_path.is_file():
        return FileResponse(requested_path)

    return FileResponse(frontend_dist / "index.html")
