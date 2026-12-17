from __future__ import annotations

import threading
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import UPLOAD_DIR
from app.database import SessionLocal
from app.models import FundamentalSnapshot, Instrument, PriceBar, Projection, TechnicalSnapshot
from app.services.holdings import holdings_from_workbook
from app.services.patterns import LABELS
from app.services.pipeline import refresh_instrument
from app.services.resolve import resolve_listing

_lock = threading.Lock()
_running: set[int] = set()


def start_scan(document_id: int) -> str:
    with _lock:
        if document_id in _running:
            return "already"
        _running.add(document_id)
    thread = threading.Thread(target=_guarded, args=(document_id,), daemon=True)
    thread.start()
    return "started"


def run_scan(document_id: int) -> None:
    db = SessionLocal()
    try:
        _scan(db, document_id)
    finally:
        db.close()


def _guarded(document_id: int) -> None:
    try:
        run_scan(document_id)
    finally:
        with _lock:
            _running.discard(document_id)


def _scan(db: Session, document_id: int) -> None:
    from app.models import Document

    document = db.get(Document, document_id)
    if document is None:
        return
    holdings = _targets(document)
    scan = {
        "status": "running",
        "total": len(holdings),
        "done": 0,
        "current": "",
        "rows": [],
    }
    _write(db, document, scan, holdings)
    for holding in holdings:
        label = holding.get("name") or holding.get("symbol") or "Name"
        scan["current"] = label
        _write(db, document, scan, holdings)
        scan["rows"].append(_one(db, holding))
        scan["done"] = len(scan["rows"])
        _write(db, document, scan, holdings)
    scan["status"] = "done"
    scan["current"] = ""
    _write(db, document, scan, holdings)


def _one(db: Session, holding: dict) -> dict:
    row = {
        "name": holding.get("name") or "",
        "isin": holding.get("isin") or "",
        "quantity": holding.get("quantity"),
        "file_price": holding.get("file_price"),
        "file_value": holding.get("file_value"),
        "symbol": holding.get("symbol") or "",
        "matched_name": "",
        "match_score": None,
        "live_price": None,
        "price_gap": None,
        "market_value": None,
        "quality": None,
        "trend": "",
        "pattern": "",
        "projection": None,
        "status": "failed",
        "error": "",
    }
    try:
        if not row["symbol"]:
            match = resolve_listing(
                row["name"],
                row["isin"],
                prefer_india=(row["isin"] or "").startswith("IN"),
            )
            if match is None:
                row["status"] = "unresolved"
                row["error"] = "No NSE or BSE listing matched this name."
                return row
            row["symbol"] = match["symbol"]
            row["matched_name"] = match["matched_name"]
            row["match_score"] = match["match_score"]
        instrument = db.scalar(select(Instrument).where(Instrument.symbol == row["symbol"]))
        if instrument is None:
            instrument = Instrument(
                symbol=row["symbol"],
                name=(row["name"] or row["symbol"])[:200],
                currency="INR" if row["symbol"].endswith((".NS", ".BO")) else "USD",
            )
            db.add(instrument)
            db.commit()
        refresh_instrument(db, instrument)
        db.commit()
        _fill_market(db, instrument, row)
        row["status"] = "scanned"
    except Exception as exc:
        db.rollback()
        row["status"] = "failed"
        row["error"] = str(exc)[:240]
    return row


def _fill_market(db: Session, instrument: Instrument, row: dict) -> None:
    latest = db.scalar(
        select(PriceBar)
        .where(PriceBar.instrument_id == instrument.id)
        .order_by(PriceBar.bar_date.desc())
        .limit(1)
    )
    fund = db.scalar(
        select(FundamentalSnapshot)
        .where(FundamentalSnapshot.instrument_id == instrument.id)
        .order_by(FundamentalSnapshot.as_of.desc())
        .limit(1)
    )
    tech = db.scalar(
        select(TechnicalSnapshot)
        .where(TechnicalSnapshot.instrument_id == instrument.id)
        .order_by(TechnicalSnapshot.as_of.desc())
        .limit(1)
    )
    projection = db.scalar(
        select(Projection)
        .where(Projection.instrument_id == instrument.id, Projection.horizon_days == 90)
        .order_by(Projection.as_of.desc())
        .limit(1)
    )
    if latest is not None:
        row["live_price"] = latest.close
        if row["file_price"] and str(row["symbol"]).endswith((".NS", ".BO")):
            row["price_gap"] = latest.close / row["file_price"] - 1
        if row["quantity"]:
            row["market_value"] = latest.close * row["quantity"]
    if fund is not None:
        row["quality"] = fund.score
    if tech is not None:
        row["trend"] = tech.trend
        row["pattern"] = tech.pattern_label or LABELS.get(tech.pattern, tech.pattern)
    if projection is not None:
        row["projection"] = projection.expected_return
    if instrument.name:
        row["matched_name"] = row["matched_name"] or instrument.name


def _targets(document) -> list[dict]:
    extracted = document.extracted or {}
    holdings = list(extracted.get("holdings") or [])
    if not holdings:
        holdings = _holdings_from_path(UPLOAD_DIR / document.stored_name)
    if holdings:
        return holdings
    return [
        {"name": symbol, "symbol": symbol, "isin": "", "quantity": None, "file_price": None, "file_value": None}
        for symbol in (extracted.get("symbols") or [])
    ]


def _holdings_from_path(path: Path) -> list[dict]:
    if not path.exists() or path.suffix.lower() not in {".xls", ".xlsx"}:
        return []
    return holdings_from_workbook(path)


def _write(db: Session, document, scan: dict, holdings: list[dict]) -> None:
    extracted = dict(document.extracted or {})
    extracted["scan"] = scan
    extracted["holdings"] = holdings
    document.extracted = extracted
    flag_modified(document, "extracted")
    db.commit()
