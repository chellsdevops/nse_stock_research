from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import UPLOAD_DIR
from app.database import DatabaseUnavailable, database_target, ping_db, public_error, reset_db_ready
from app.routes import router
from app.web import render

STATIC = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(title="Fieldnote", lifespan=lifespan)
app.include_router(router)
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


@app.get("/health")
def health():
    try:
        ping_db()
    except Exception as exc:
        reset_db_ready()
        return JSONResponse(
            {"ok": False, "database": database_target(), "error": public_error(exc)},
            status_code=503,
        )
    return {"ok": True, "database": database_target()}


@app.exception_handler(DatabaseUnavailable)
def database_down(request: Request, exc: DatabaseUnavailable):
    return render(
        request,
        "db_error.html",
        {"title": "Database", "nav": "", "message": exc.message, "target": database_target()},
        status_code=503,
    )


@app.exception_handler(StarletteHTTPException)
def http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return render(request, "not_found.html", {"title": "Not found", "nav": ""}, status_code=404)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
