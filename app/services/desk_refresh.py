from __future__ import annotations

import threading
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal, init_db
from app.models import Instrument
from app.services.crawl import CrawlError, refresh_company_page
from app.services.market import MarketDataError
from app.services.news import fetch_news, replace_news
from app.services.pipeline import refresh_instrument

_lock = threading.Lock()
_state = {
    "status": "idle",
    "total": 0,
    "done": 0,
    "current": "",
    "failed": 0,
    "message": "",
}


def refresh_status() -> dict:
    with _lock:
        state = dict(_state)
    state["running"] = state["status"] == "running"
    return state


def start_refresh() -> str:
    with _lock:
        if _state["status"] == "running":
            return "already"
        _state.update(
            {
                "status": "running",
                "total": 0,
                "done": 0,
                "current": "",
                "failed": 0,
                "message": "Starting the market refresh.",
            }
        )
    thread = threading.Thread(target=_guarded, daemon=True)
    thread.start()
    return "started"


def _guarded() -> None:
    try:
        _run()
    except Exception as exc:
        with _lock:
            _state["status"] = "error"
            _state["current"] = ""
            _state["message"] = str(exc)[:300]


def _run() -> None:
    init_db()
    db = SessionLocal()
    try:
        ids = list(db.scalars(select(Instrument.id).order_by(Instrument.symbol)))
        with _lock:
            _state["total"] = len(ids)
        failed = 0
        for instrument_id in ids:
            instrument = db.get(Instrument, instrument_id)
            if instrument is None:
                continue
            with _lock:
                _state["current"] = instrument.symbol
            if not _one(db, instrument):
                failed += 1
            with _lock:
                _state["done"] = _state["done"] + 1
                _state["failed"] = failed
        with _lock:
            done = _state["done"]
            total = _state["total"]
            _state["status"] = "done"
            _state["current"] = ""
            _state["message"] = _finish_message(done, total, failed)
    finally:
        db.close()


def _one(db: Session, instrument: Instrument) -> bool:
    ok = True
    try:
        refresh_instrument(db, instrument)
        db.commit()
    except (MarketDataError, Exception):
        db.rollback()
        ok = False
    try:
        refresh_company_page(db, instrument, force=True)
    except CrawlError:
        ok = False
    except Exception:
        db.rollback()
        ok = False
    try:
        replace_news(db, instrument.id, fetch_news(instrument.symbol))
        db.commit()
    except Exception:
        db.rollback()
    return ok


def _finish_message(done: int, total: int, failed: int) -> str:
    when = datetime.now(timezone.utc).strftime("%H:%M UTC")
    if failed:
        return f"Refreshed {done - failed} of {total} names by {when}. {failed} could not be fully updated."
    return f"Refreshed prices, fundamentals, and news for {total} names at {when}."
