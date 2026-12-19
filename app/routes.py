from __future__ import annotations

import math
import re
import uuid
from datetime import date, datetime, timedelta
from io import BytesIO
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, StreamingResponse
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import MAX_UPLOAD_BYTES, UPLOAD_DIR
from app.database import get_db
from app.desk import (
    dashboard,
    document_page,
    instrument_page,
    research_detail,
    research_form,
    research_page,
)
from app.models import Document, FundamentalSnapshot, Instrument, ResearchEntry, TechnicalSnapshot
from app.present import ACTIONS
from app.services.documents import parse_upload
from app.services.fundamentals import RATIO_FIELDS, score_values
from app.services.market import MarketDataError
from app.services.patterns import LABELS
from app.services.pipeline import refresh_instrument
from app.web import render

router = APIRouter()
SYMBOL_RE = re.compile(r"^[A-Z0-9.^=-]{1,20}$")
ACTION_CODES = {code for code, _label in ACTIONS}


def _redirect(path: str, msg: str | None = None, err: str | None = None) -> RedirectResponse:
    params = []
    if msg:
        params.append("msg=" + quote(msg))
    if err:
        params.append("err=" + quote(err[:240]))
    if params:
        path = path + ("&" if "?" in path else "?") + "&".join(params)
    return RedirectResponse(path, status_code=303)


def _symbol(raw: str) -> str:
    return raw.strip().upper().replace(" ", "")


def _instrument(db: Session, symbol: str) -> Instrument:
    instrument = db.scalar(select(Instrument).where(Instrument.symbol == symbol.upper()))
    if instrument is None:
        raise HTTPException(status_code=404)
    return instrument


def _optional_float(raw: str | None, ratio: bool = False) -> float | None:
    if raw is None:
        return None
    percent = "%" in raw
    text = raw.strip().replace(",", "").replace("$", "").replace("%", "")
    if text == "":
        return None
    value = float(text)
    if math.isnan(value) or math.isinf(value):
        raise ValueError("Enter a finite number.")
    if ratio and percent:
        value /= 100.0
    return value


def _parse_day(raw: str) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date()


@router.post("/refresh")
def refresh_desk():
    from app.services.desk_refresh import start_refresh

    if start_refresh() == "already":
        return _redirect("/", msg="A market refresh is already running.")
    return _redirect("/")


@router.get("/")
def home(request: Request, sort: str = "value", direction: str = "desc", db: Session = Depends(get_db)):
    return render(
        request,
        "dashboard.html",
        {"title": "Desk", "nav": "desk", "desk": dashboard(db, sort, direction)},
    )


@router.post("/instruments")
def add_instrument(
    symbol: str = Form(...),
    next: str = Form(""),
    db: Session = Depends(get_db),
):
    cleaned = _symbol(symbol)
    if not SYMBOL_RE.fullmatch(cleaned):
        return _redirect("/", err="Use a symbol such as AAPL or RELIANCE.NS.")
    existing = db.scalar(select(Instrument).where(Instrument.symbol == cleaned))
    destination = next if next.startswith("/") and not next.startswith("//") else f"/instruments/{quote(cleaned)}"
    if existing:
        return _redirect(destination, msg=f"{cleaned} is already on the desk.")
    instrument = Instrument(symbol=cleaned, name=cleaned)
    db.add(instrument)
    db.commit()
    try:
        refresh_instrument(db, instrument)
        db.commit()
    except (MarketDataError, Exception) as exc:
        db.rollback()
        return _redirect(f"/instruments/{quote(cleaned)}", err=f"Saved {cleaned}, but prices were not loaded. {exc}")
    return _redirect(destination, msg=f"Tracked {cleaned} and saved a fresh read.")


@router.get("/instruments/{symbol}")
def instrument_detail(symbol: str, request: Request, db: Session = Depends(get_db)):
    instrument = _instrument(db, symbol)
    crawl_error = _crawl_company(db, instrument, force=False)
    page = instrument_page(db, instrument)
    page["crawl_error"] = crawl_error
    return render(request, "instrument.html", {"title": instrument.symbol, "nav": "desk", "item": page})


def _crawl_company(db: Session, instrument: Instrument, force: bool) -> str:
    from app.services.crawl import CrawlError, refresh_company_page

    try:
        refresh_company_page(db, instrument, force=force)
    except CrawlError as exc:
        return str(exc)
    return ""


@router.post("/instruments/{symbol}/crawl")
def crawl_instrument(symbol: str, db: Session = Depends(get_db)):
    instrument = _instrument(db, symbol)
    error = _crawl_company(db, instrument, force=True)
    if error:
        return _redirect(f"/instruments/{quote(instrument.symbol)}", err=error)
    return _redirect(f"/instruments/{quote(instrument.symbol)}", msg="Saved a fresh read from the company page.")


@router.post("/instruments/{symbol}/refresh")
def refresh(symbol: str, db: Session = Depends(get_db)):
    instrument = _instrument(db, symbol)
    try:
        result = refresh_instrument(db, instrument)
        db.commit()
        _crawl_company(db, instrument, force=True)
        from app.services.news import fetch_news, replace_news

        replace_news(db, instrument.id, fetch_news(instrument.symbol))
        db.commit()
    except Exception as exc:
        db.rollback()
        return _redirect(f"/instruments/{quote(instrument.symbol)}", err=str(exc))
    fund = "n/a" if result["fund_score"] is None else str(result["fund_score"])
    tech = "n/a" if result["tech_score"] is None else str(result["tech_score"])
    return _redirect(
        f"/instruments/{quote(instrument.symbol)}",
        msg=f"Saved {result['bars']} sessions. Quality {fund}. Trend {tech}.",
    )


@router.post("/instruments/{symbol}/settings")
def update_settings(
    symbol: str,
    review_interval_days: int = Form(...),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    instrument = _instrument(db, symbol)
    instrument.review_interval_days = min(365, max(7, review_interval_days))
    instrument.notes = notes.strip()[:4000]
    db.commit()
    return _redirect(f"/instruments/{quote(instrument.symbol)}", msg="Review settings saved.")


@router.post("/instruments/{symbol}/delete")
def delete_instrument(symbol: str, db: Session = Depends(get_db)):
    instrument = _instrument(db, symbol)
    db.delete(instrument)
    db.commit()
    return _redirect("/", msg=f"Removed {symbol.upper()}. Uploaded files stay in the library.")


@router.get("/upload")
def upload_page(request: Request, db: Session = Depends(get_db)):
    instruments = db.scalars(select(Instrument).order_by(Instrument.symbol)).all()
    documents = db.scalars(select(Document).order_by(Document.uploaded_at.desc()).limit(12)).all()
    return render(
        request,
        "upload.html",
        {
            "title": "Upload",
            "nav": "upload",
            "instruments": instruments,
            "documents": documents,
        },
    )


@router.get("/upload/template")
def upload_template(kind: str = "nse"):
    book = Workbook()
    sheet = book.active
    sheet.title = "holdings"
    if kind == "isin":
        sheet.append(["ISIN no", "QTY"])
        sheet.append(["INE002A01018", 10])
        filename = "fieldnote-isin-template.xlsx"
    else:
        sheet.append(["NSE name", "QTY"])
        sheet.append(["RELIANCE", 10])
        filename = "fieldnote-template.xlsx"
    stream = BytesIO()
    book.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/upload")
def upload_file(
    file: UploadFile = File(...),
    instrument_id: str = Form(""),
    kind: str = Form("nse"),
    db: Session = Depends(get_db),
):
    original = file.filename or "upload"
    suffix = "." + original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if suffix not in {".xls", ".xlsx"}:
        return _redirect("/upload", err="Upload an Excel file.")
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        return _redirect("/upload", err="That file is larger than 15 MB.")
    if not content:
        return _redirect("/upload", err="That file is empty.")

    stored_name = f"{uuid.uuid4().hex}{suffix}"
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / stored_name
    path.write_bytes(content)

    linked_id = int(instrument_id) if instrument_id.strip().isdigit() else None
    if linked_id is not None and db.get(Instrument, linked_id) is None:
        linked_id = None

    document = Document(
        instrument_id=linked_id,
        original_name=original[:255],
        stored_name=stored_name,
        content_type=file.content_type or "",
        byte_size=len(content),
    )
    try:
        extracted = parse_upload(path)
        if kind == "isin":
            from app.services.holdings import holdings_from_workbook

            extracted["holdings"] = holdings_from_workbook(path, kind="isin")
        holdings = extracted.get("holdings") or []
        extracted["holding_kind"] = "isin" if kind == "isin" or (holdings and holdings[0].get("kind") == "isin") else "nse"
        document.extracted = extracted
        if holdings:
            document.parse_status = "uploaded"
        else:
            document.parse_status = "failed"
            if extracted["holding_kind"] == "isin":
                document.parse_error = "The sheet needs two columns: ISIN no and QTY."
            else:
                document.parse_error = "The sheet needs two columns: NSE name and QTY."
        if document.instrument_id is None and extracted.get("symbols"):
            match = db.scalar(select(Instrument).where(Instrument.symbol == extracted["symbols"][0]))
            if match is not None:
                document.instrument_id = match.id
    except Exception as exc:
        document.parse_status = "failed"
        document.parse_error = str(exc)[:500]
        document.extracted = {"symbols": [], "sheets": [], "facts": [], "excerpt": "", "warnings": []}
    db.add(document)
    db.commit()
    return _redirect(f"/documents/{document.id}", msg="File stored.")


@router.get("/documents")
def document_list(request: Request, db: Session = Depends(get_db)):
    documents = db.scalars(select(Document).order_by(Document.uploaded_at.desc()).limit(100)).all()
    return render(
        request,
        "documents.html",
        {"title": "Library", "nav": "upload", "documents": documents},
    )


@router.post("/documents/{document_id}/scan")
def scan_document(document_id: int, db: Session = Depends(get_db)):
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404)
    from app.services.scan import start_scan

    state = start_scan(document_id)
    if state == "already":
        return _redirect(f"/documents/{document_id}", msg="A scan of this file is already running.")
    return _redirect(
        f"/documents/{document_id}",
        msg="Match started. Each row is saved as it finishes, and this page refreshes.",
    )


@router.post("/documents/{document_id}/rows/{index}/retry")
def retry_holding_row(
    document_id: int,
    index: int,
    nse_name: str = Form(""),
    isin: str = Form(""),
    db: Session = Depends(get_db),
):
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404)
    from app.services.scan import retry_holding, scan_running

    kind = ((document.extracted or {}).get("holding_kind") or "nse")
    if scan_running(document_id):
        wait = "Wait for the ISIN check to finish before retrying a row." if kind == "isin" else "Wait for the NSE check to finish before retrying a name."
        return _redirect(f"/documents/{document_id}", err=wait)
    state = retry_holding(document_id, index, isin or nse_name)
    if state == "empty":
        return _redirect(f"/documents/{document_id}", err="Enter a value before retrying.")
    if state != "ok":
        return _redirect(f"/documents/{document_id}", err="That row could not be retried.")
    done = "Retried the edited ISIN." if kind == "isin" else "Retried the edited NSE name."
    return _redirect(f"/documents/{document_id}", msg=done)


@router.get("/documents/{document_id}")
def document_detail(document_id: int, request: Request, db: Session = Depends(get_db)):
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404)
    return render(
        request,
        "document.html",
        {"title": document.original_name, "nav": "upload", "doc": document_page(db, document)},
    )


def _apply_from_request(document, instrument, db, values):
    scored = score_values(values)
    db.add(
        FundamentalSnapshot(
            instrument_id=instrument.id,
            source="upload",
            summary=scored["summary"],
            score=scored["score"],
            factors=scored["factors"],
            raw={"document_id": document.id, "filename": document.original_name},
            **scored["values"],
        )
    )
    document.instrument_id = instrument.id
    db.commit()
    return _redirect(
        f"/instruments/{quote(instrument.symbol)}",
        msg="Saved a fundamental snapshot from the uploaded file.",
    )


@router.post("/documents/{document_id}/save")
def save_document_facts(
    document_id: int,
    instrument_id: int = Form(...),
    market_cap: str = Form(""),
    pe: str = Form(""),
    forward_pe: str = Form(""),
    pb: str = Form(""),
    ps: str = Form(""),
    eps: str = Form(""),
    revenue: str = Form(""),
    revenue_growth: str = Form(""),
    profit_margin: str = Form(""),
    operating_margin: str = Form(""),
    roe: str = Form(""),
    roa: str = Form(""),
    debt_to_equity: str = Form(""),
    current_ratio: str = Form(""),
    free_cash_flow: str = Form(""),
    dividend_yield: str = Form(""),
    beta: str = Form(""),
    db: Session = Depends(get_db),
):
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404)
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        return _redirect(f"/documents/{document_id}", err="Choose a tracked symbol before saving figures.")
    raw = {
        "market_cap": market_cap,
        "pe": pe,
        "forward_pe": forward_pe,
        "pb": pb,
        "ps": ps,
        "eps": eps,
        "revenue": revenue,
        "revenue_growth": revenue_growth,
        "profit_margin": profit_margin,
        "operating_margin": operating_margin,
        "roe": roe,
        "roa": roa,
        "debt_to_equity": debt_to_equity,
        "current_ratio": current_ratio,
        "free_cash_flow": free_cash_flow,
        "dividend_yield": dividend_yield,
        "beta": beta,
    }
    values = {}
    try:
        for field, text in raw.items():
            values[field] = _optional_float(text, ratio=field in RATIO_FIELDS)
    except ValueError as exc:
        return _redirect(f"/documents/{document_id}", err=str(exc))
    if not any(value is not None for value in values.values()):
        return _redirect(f"/documents/{document_id}", err="Enter at least one figure to save.")
    return _apply_from_request(document, instrument, db, values)


@router.post("/documents/{document_id}/delete")
def delete_document(document_id: int, db: Session = Depends(get_db)):
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404)
    path = UPLOAD_DIR / document.stored_name
    path.unlink(missing_ok=True)
    db.delete(document)
    db.commit()
    return _redirect("/documents", msg="Deleted the file.")


@router.get("/research")
def research_home(request: Request, db: Session = Depends(get_db)):
    return render(
        request,
        "research_list.html",
        {"title": "Research", "nav": "research", "page": research_page(db)},
    )


@router.get("/research/new")
def new_research(request: Request, symbol: str = "", db: Session = Depends(get_db)):
    return render(
        request,
        "research_form.html",
        {
            "title": "New note",
            "nav": "research",
            "form": research_form(db, symbol or None),
            "actions": ACTIONS,
        },
    )


@router.post("/research")
def create_research(
    symbol: str = Form(...),
    researched_on: str = Form(...),
    price: str = Form(...),
    pattern: str = Form(...),
    pattern_note: str = Form(""),
    thesis: str = Form(""),
    risks: str = Form(""),
    conviction: int = Form(3),
    action: str = Form("watch"),
    next_review_on: str = Form(...),
    db: Session = Depends(get_db),
):
    instrument = db.scalar(select(Instrument).where(Instrument.symbol == _symbol(symbol)))
    if instrument is None:
        return _redirect("/research/new", err="Track the symbol before writing a note.")
    if pattern not in LABELS:
        return _redirect(f"/research/new?symbol={quote(instrument.symbol)}", err="Choose a pattern.")
    if action not in ACTION_CODES:
        return _redirect(f"/research/new?symbol={quote(instrument.symbol)}", err="Choose an action.")
    if conviction not in {1, 2, 3, 4, 5}:
        return _redirect(f"/research/new?symbol={quote(instrument.symbol)}", err="Conviction must be from 1 to 5.")
    try:
        px = _optional_float(price)
        day = _parse_day(researched_on)
        review_on = _parse_day(next_review_on)
    except (ValueError, TypeError):
        return _redirect(f"/research/new?symbol={quote(instrument.symbol)}", err="Check the price and dates.")
    if px is None or px <= 0:
        return _redirect(f"/research/new?symbol={quote(instrument.symbol)}", err="Enter a price above zero.")

    history = db.scalars(
        select(ResearchEntry)
        .where(ResearchEntry.instrument_id == instrument.id)
        .order_by(ResearchEntry.researched_on.asc(), ResearchEntry.created_at.asc())
    ).all()
    prior = history[-1] if history else None
    first = history[0] if history else None
    growth = (px / prior.price - 1) if prior and prior.price else None
    since_first = (px / first.price - 1) if first and first.price else None
    tech = db.scalar(
        select(TechnicalSnapshot)
        .where(TechnicalSnapshot.instrument_id == instrument.id)
        .order_by(TechnicalSnapshot.as_of.desc())
        .limit(1)
    )
    if review_on < day:
        review_on = day + timedelta(days=instrument.review_interval_days or 30)
    entry = ResearchEntry(
        instrument_id=instrument.id,
        researched_on=day,
        price=px,
        prior_price=prior.price if prior else None,
        growth=growth,
        growth_since_first=since_first,
        detected_pattern=tech.pattern if tech else "",
        pattern=pattern,
        pattern_note=pattern_note.strip()[:1000],
        thesis=thesis.strip()[:4000],
        risks=risks.strip()[:4000],
        conviction=conviction,
        action=action,
        next_review_on=review_on,
    )
    db.add(entry)
    db.commit()
    return _redirect(f"/research/{entry.id}", msg="Research note saved.")


@router.get("/research/{entry_id}")
def show_research(entry_id: int, request: Request, db: Session = Depends(get_db)):
    entry = db.get(ResearchEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404)
    return render(
        request,
        "research_detail.html",
        {"title": f"{entry.instrument.symbol} note", "nav": "research", "note": research_detail(entry)},
    )
