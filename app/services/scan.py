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
from app.services.resolve import resolve_isin, resolve_nse

_lock = threading.Lock()
_running: set[int] = set()
_set_running: set[int] = set()


def scan_running(document_id: int) -> bool:
    with _lock:
        return document_id in _running


def set_scan_running(set_id: int) -> bool:
    with _lock:
        return set_id in _set_running


def start_set_scan(set_id: int) -> str:
    with _lock:
        if set_id in _set_running:
            return "already"
        _set_running.add(set_id)
    thread = threading.Thread(target=_guarded_set, args=(set_id,), daemon=True)
    thread.start()
    return "started"


def _guarded_set(set_id: int) -> None:
    try:
        from app.models import Document

        db = SessionLocal()
        try:
            document_ids = list(
                db.scalars(select(Document.id).where(Document.set_id == set_id).order_by(Document.id)).all()
            )
        finally:
            db.close()
        for document_id in document_ids:
            with _lock:
                if document_id in _running:
                    continue
                _running.add(document_id)
            try:
                run_scan(document_id)
            finally:
                with _lock:
                    _running.discard(document_id)
    finally:
        with _lock:
            _set_running.discard(set_id)


def retry_holding(document_id: int, index: int, name: str) -> str:
    db = SessionLocal()
    try:
        from app.models import Document

        document = db.get(Document, document_id)
        if document is None:
            return "missing"
        extracted = dict(document.extracted or {})
        holdings = list(extracted.get("holdings") or [])
        if index < 0 or index >= len(holdings):
            return "missing"
        cleaned = " ".join((name or "").split())
        if not cleaned:
            return "empty"
        holdings[index] = dict(holdings[index])
        if holdings[index].get("kind") == "isin" or (holdings[index].get("isin") and not holdings[index].get("name")):
            holdings[index]["isin"] = cleaned.upper().replace(" ", "")
            holdings[index]["kind"] = "isin"
        else:
            holdings[index]["name"] = cleaned
        holdings[index].pop("symbol", None)
        scan = dict(extracted.get("scan") or {})
        rows = list(scan.get("rows") or [])
        while len(rows) < len(holdings):
            rows.append({})
        previous = rows[index].get("symbol") or ""
        rows[index] = _one(db, holdings[index])
        rows[index]["index"] = index
        current = rows[index].get("symbol") or ""
        scan["rows"] = rows
        scan["status"] = scan.get("status") or "done"
        scan["total"] = len(holdings)
        scan["done"] = len([row for row in rows if row.get("status")])
        _write(db, document, scan, holdings)
        if previous and previous != current:
            _retire_replaced(db, [previous], [current])
        return "ok"
    finally:
        db.close()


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
    previous = [
        row.get("symbol") or ""
        for row in ((document.extracted or {}).get("scan") or {}).get("rows") or []
    ]
    scan = {
        "status": "running",
        "total": len(holdings),
        "done": 0,
        "current": "",
        "rows": [],
    }
    _write(db, document, scan, holdings)
    for holding in holdings:
        label = holding.get("name") or holding.get("isin") or holding.get("symbol") or "Name"
        scan["current"] = label
        _write(db, document, scan, holdings)
        row = _one(db, holding)
        row["index"] = len(scan["rows"])
        scan["rows"].append(row)
        scan["done"] = len(scan["rows"])
        _write(db, document, scan, holdings)
    scan["status"] = "done"
    scan["current"] = ""
    _write(db, document, scan, holdings)
    current = [row.get("symbol") or "" for row in scan["rows"]]
    _retire_replaced(db, previous, current)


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
            if holding.get("kind") == "isin" or (row["isin"] and not row["name"]):
                match = resolve_isin(row["isin"])
                missing = "No listing matched this ISIN. Edit the ISIN and retry."
            else:
                match = resolve_nse(row["name"])
                missing = "No NSE listing matched this name. Edit the NSE name and retry."
            if match is None:
                row["status"] = "unresolved"
                row["error"] = missing
                return row
            row["symbol"] = match["symbol"]
            row["matched_name"] = match["matched_name"]
            row["match_score"] = match["match_score"]
        instrument = db.scalar(select(Instrument).where(Instrument.symbol == row["symbol"]))
        if instrument is None:
            instrument = Instrument(
                symbol=row["symbol"],
                name=(row["name"] or row["matched_name"] or row["symbol"])[:200],
                currency="INR" if row["symbol"].endswith((".NS", ".BO")) else "USD",
            )
            db.add(instrument)
            db.flush()
        refresh_instrument(db, instrument)
        db.commit()
        try:
            from app.services.crawl import refresh_company_page

            refresh_company_page(db, instrument, force=False)
        except Exception:
            db.rollback()
        instrument = db.scalar(select(Instrument).where(Instrument.symbol == row["symbol"]))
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


def _retire_replaced(db: Session, previous: list[str], current: list[str]) -> None:
    from app.models import Document

    held = {symbol for symbol in current if symbol}
    for document in db.scalars(select(Document)).all():
        for row in ((document.extracted or {}).get("scan") or {}).get("rows") or []:
            symbol = row.get("symbol") or ""
            if symbol:
                held.add(symbol)
    for symbol in previous:
        if not symbol or symbol in held:
            continue
        instrument = db.scalar(select(Instrument).where(Instrument.symbol == symbol))
        if instrument is not None:
            db.delete(instrument)
    db.commit()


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
