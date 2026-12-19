from __future__ import annotations

import re

from sqlalchemy import create_engine, select, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import sessionmaker

from app.config import DATABASE_URL
from app.models import Base, Document, UploadSet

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
    _ensure_upload_schema()
    _ready = True


def _ensure_upload_schema() -> None:
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS set_id INTEGER"))
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_documents_set_id ON documents (set_id)"
            )
        )
    from app.services.uploads import holding_kind

    db = SessionLocal()
    try:
        orphans = db.scalars(select(Document).where(Document.set_id.is_(None)).order_by(Document.id)).all()
        for document in orphans:
            upload_set = UploadSet(kind=holding_kind(document), status="active")
            db.add(upload_set)
            db.flush()
            document.set_id = upload_set.id
        if orphans:
            db.commit()
    finally:
        db.close()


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
