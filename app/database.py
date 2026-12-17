from __future__ import annotations

import re

from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import sessionmaker

from app.config import DATABASE_URL
from app.models import Base

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

_ready = False


class DatabaseUnavailable(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def database_target() -> str:
    try:
        url = make_url(DATABASE_URL)
    except Exception:
        return "PostgreSQL"
    host = url.host or "localhost"
    port = url.port or 5432
    name = url.database or ""
    return f"{host}:{port}/{name}"


def public_error(exc: Exception) -> str:
    text_value = str(exc)
    text_value = re.sub(r"postgres(?:ql)?(?:\+\w+)?://\S+", "postgresql://…", text_value)
    return text_value[:500]


def init_db() -> None:
    global _ready
    if _ready:
        return
    Base.metadata.create_all(bind=engine)
    _ready = True


def reset_db_ready() -> None:
    global _ready
    _ready = False
    engine.dispose()


def get_db():
    try:
        init_db()
        db = SessionLocal()
    except Exception as exc:
        reset_db_ready()
        raise DatabaseUnavailable(public_error(exc)) from exc
    try:
        yield db
    finally:
        db.close()


def ping_db() -> None:
    init_db()
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
