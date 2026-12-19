from __future__ import annotations

import math
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Document,
    FundamentalSnapshot,
    Instrument,
    NewsItem,
    PriceBar,
    Projection,
    ResearchEntry,
    TechnicalSnapshot,
    UploadHistory,
    UploadSet,
)
from app.present import (
    TREND_LABELS,
    compact,
    coverage_label,
    form_number,
    money,
    num,
    ratio_class,
    signed_ratio,
    stamp_date,
    stamp_dt,
)
from app.services.charts import PALETTE, column_chart, donut_chart, hbar_chart, price_chart
from app.services.statements import read_balance_sheet
from app.services.desk_refresh import refresh_status
from app.services.documents import suggest_fundamentals
from app.services.fundamentals import SNAPSHOT_FIELDS
from app.services.patterns import LABELS
from app.services.projection import HORIZON_LABELS
from app.services.technicals import indicator_frame

FUND_LINES = (
    ("Market cap", "market_cap", "compact"),
    ("Trailing P/E", "pe", "num"),
    ("Forward P/E", "forward_pe", "num"),
    ("Price / book", "pb", "num"),
    ("Price / sales", "ps", "num"),
    ("EPS", "eps", "num"),
    ("Revenue", "revenue", "compact"),
    ("Revenue growth", "revenue_growth", "ratio"),
    ("Profit margin", "profit_margin", "ratio"),
    ("Operating margin", "operating_margin", "ratio"),
    ("Return on equity", "roe", "ratio"),
    ("Return on assets", "roa", "ratio"),
    ("Debt / equity", "debt_to_equity", "num"),
    ("Current ratio", "current_ratio", "num"),
    ("Free cash flow", "free_cash_flow", "compact"),
    ("Dividend yield", "dividend_yield", "ratio"),
    ("Beta", "beta", "num"),
)

TECH_LINES = (
    ("Close", "close", "num"),
    ("20-session return", "return_20d", "ratio"),
    ("20-day average", "sma_20", "num"),
    ("50-day average", "sma_50", "num"),
    ("200-day average", "sma_200", "num"),
    ("RSI 14", "rsi_14", "num"),
    ("MACD", "macd", "num"),
    ("MACD signal", "macd_signal", "num"),
    ("MACD histogram", "macd_hist", "num"),
    ("Bollinger upper", "bb_upper", "num"),
    ("Bollinger lower", "bb_lower", "num"),
    ("ATR 14", "atr_14", "num"),
    ("20-session low", "support", "num"),
    ("20-session high", "resistance", "num"),
    ("Volume ratio", "volume_ratio", "num"),
)


SORT_OPTIONS = (
    ("value", "Market value"),
    ("symbol", "Symbol"),
    ("change", "Day change"),
    ("trend", "Trend"),
    ("quality", "Quality"),
    ("score", "Trend score"),
    ("projection", "90-session base"),
)


def dashboard(db: Session, sort: str = "value", direction: str = "desc") -> dict:
    if sort not in {key for key, _label in SORT_OPTIONS}:
        sort = "value"
    if direction not in {"asc", "desc"}:
        direction = "desc"
    holdings = holding_book(db)
    instruments = db.scalars(select(Instrument).order_by(Instrument.symbol)).all()
    rows = []
    needs_note = 0
    overdue = 0
    totals: dict[str, float] = {}
    file_totals: dict[str, float] = {}
    for instrument in instruments:
        state, state_class = _review_state(db, instrument)
        if state_class == "new":
            needs_note += 1
        elif state_class == "bad":
            overdue += 1
        latest, previous = _last_two_bars(db, instrument.id)
        change = None
        if latest and previous and previous.close:
            change = latest.close / previous.close - 1
        tech = _latest(db, TechnicalSnapshot, instrument.id)
        fund = _latest(db, FundamentalSnapshot, instrument.id)
        projection = _latest_projection(db, instrument.id, 90)
        book = holdings.get(instrument.symbol) or {}
        quantity = book.get("quantity")
        value_amount = (latest.close * quantity) if latest and quantity else None
        currency = instrument.currency or ""
        if value_amount is not None and currency:
            totals[currency] = totals.get(currency, 0) + value_amount
        industry = (instrument.industry or "").strip() or (instrument.sector or "").strip() or "Unclassified"
        file_value = book.get("file_value")
        if isinstance(file_value, (int, float)) and currency:
            file_totals[currency] = file_totals.get(currency, 0) + file_value
        trend_code = tech.trend if tech else ""
        rows.append(
            {
                "symbol": instrument.symbol,
                "name": instrument.name or instrument.symbol,
                "currency": currency,
                "industry": industry,
                "sector": (instrument.sector or "").strip() or "Unclassified",
                "price": money(latest.close, currency) if latest else "—",
                "price_n": latest.close if latest else None,
                "change": signed_ratio(change),
                "change_n": change,
                "change_class": ratio_class(change),
                "trend": TREND_LABELS.get(trend_code, "—") if tech else "—",
                "trend_class": {"up": "up", "down": "down"}.get(trend_code, "flat"),
                "trend_n": {"up": 2, "sideways": 1, "down": 0}.get(trend_code),
                "pattern": tech.pattern_label if tech and tech.pattern_label else "—",
                "quantity": num(quantity, 0) if quantity is not None else "—",
                "value": money(value_amount, currency) if value_amount is not None else "—",
                "value_n": value_amount,
                "share": "—",
                "share_n": None,
                "fund": str(fund.score) if fund and fund.score is not None else "—",
                "quality_n": fund.score if fund and fund.score is not None else None,
                "tech": str(tech.score) if tech and tech.score is not None else "—",
                "score_n": tech.score if tech and tech.score is not None else None,
                "projection": signed_ratio(projection.expected_return) if projection else "—",
                "projection_n": projection.expected_return if projection else None,
                "projection_class": ratio_class(projection.expected_return) if projection else "flat",
                "growth_n": tech.return_20d if tech and tech.return_20d is not None else None,
                "revenue_growth_n": fund.revenue_growth if fund and fund.revenue_growth is not None else None,
                "review": state,
                "review_class": state_class,
            }
        )
    _apply_shares(rows, totals)
    allocation = allocation_from_rows(rows)
    rows = _order_rows(rows, sort, direction)
    return {
        "rows": rows,
        "allocation": allocation,
        "count": len(rows),
        "needs_note": needs_note,
        "overdue": overdue,
        "sort": sort,
        "direction": direction,
        "sort_options": [{"key": key, "label": label} for key, label in SORT_OPTIONS],
        "totals": [
            {
                "currency": currency,
                "value": money(amount, currency),
                "file": money(file_totals.get(currency), currency) if currency in file_totals else "",
                "gap": signed_ratio(amount / file_totals[currency] - 1) if file_totals.get(currency) else "",
                "gap_class": ratio_class(amount / file_totals[currency] - 1) if file_totals.get(currency) else "flat",
            }
            for currency, amount in sorted(totals.items())
        ],
        "refresh": refresh_status(),
        "news": _news_feed(db, limit=12),
    }


def instrument_page(db: Session, instrument: Instrument) -> dict:
    bars = db.scalars(
        select(PriceBar)
        .where(PriceBar.instrument_id == instrument.id)
        .order_by(PriceBar.bar_date.asc())
    ).all()
    latest = bars[-1] if bars else None
    previous = bars[-2] if len(bars) > 1 else None
    change = None
    if latest and previous and previous.close:
        change = latest.close / previous.close - 1
    currency = instrument.currency or ""
    fund = _latest(db, FundamentalSnapshot, instrument.id)
    tech = _latest(db, TechnicalSnapshot, instrument.id)
    projections = _projection_set(db, instrument.id)
    research = db.scalars(
        select(ResearchEntry)
        .where(ResearchEntry.instrument_id == instrument.id)
        .order_by(ResearchEntry.researched_on.desc(), ResearchEntry.created_at.desc())
    ).all()
    documents = db.scalars(
        select(Document)
        .where(Document.instrument_id == instrument.id)
        .order_by(Document.uploaded_at.desc())
    ).all()
    return {
        "symbol": instrument.symbol,
        "name": instrument.name or instrument.symbol,
        "exchange": instrument.exchange,
        "sector": instrument.sector,
        "industry": instrument.industry,
        "currency": currency,
        "notes": instrument.notes or "",
        "interval": instrument.review_interval_days,
        "refreshed": stamp_dt(instrument.refreshed_at),
        "price": money(latest.close, currency) if latest else "—",
        "as_of": stamp_date(latest.bar_date) if latest else "—",
        "change": signed_ratio(change),
        "change_class": ratio_class(change),
        "has_data": bool(bars),
        "chart_svg": _chart(bars),
        "recent_bars": [
            {
                "date": stamp_date(bar.bar_date),
                "open": num(bar.open),
                "high": num(bar.high),
                "low": num(bar.low),
                "close": num(bar.close),
                "volume": compact(bar.volume),
            }
            for bar in reversed(bars[-8:])
        ],
        "fundamental": _fundamental_block(fund),
        "technical": _technical_block(tech),
        "projections": [_projection_card(item, currency) for item in projections],
        "news": _news_feed(db, instrument_id=instrument.id, limit=6),
        "research": [_research_row(item) for item in research],
        "documents": [_document_row(item) for item in documents],
        "fund_history": [
            {
                "when": stamp_dt(item.as_of),
                "score": item.score if item.score is not None else "—",
                "source": item.source,
            }
            for item in _history(db, FundamentalSnapshot, instrument.id)
        ],
        "tech_history": [
            {
                "when": stamp_dt(item.as_of),
                "score": item.score if item.score is not None else "—",
                "pattern": item.pattern_label or item.pattern,
            }
            for item in _history(db, TechnicalSnapshot, instrument.id)
        ],
        "projection_history": [
            {
                "when": stamp_dt(item.as_of),
                "base": money(item.base_price, currency),
                "ret": signed_ratio(item.expected_return),
                "ret_class": ratio_class(item.expected_return),
            }
            for item in _projection_history(db, instrument.id)
        ],
    }


def document_page(db: Session, document: Document) -> dict:
    instruments = db.scalars(select(Instrument).order_by(Instrument.symbol)).all()
    extracted = document.extracted or {}
    suggested = suggest_fundamentals(extracted)
    facts = extracted.get("facts") or []
    conversions = []
    for fact in facts:
        metric = fact.get("metric")
        if fact.get("unit") == "percent" and metric in suggested and suggested[metric] is not None:
            conversions.append(f"{metric.replace('_', ' ')} {fact['value']:g}% → {suggested[metric]:.4g}")
    sheets = []
    for sheet in extracted.get("sheets") or []:
        rows = sheet.get("rows") or []
        sheets.append(
            {
                "name": sheet.get("name") or "Sheet",
                "columns": sheet.get("columns") or [],
                "rows": rows[:8],
                "shown": min(8, len(rows)),
                "total": sheet.get("row_count") or len(rows),
            }
        )
    symbols = extracted.get("symbols") or []
    known = {item.symbol for item in instruments}
    return {
        "id": document.id,
        "name": document.original_name,
        "size": compact(document.byte_size),
        "status": document.parse_status,
        "error": document.parse_error,
        "uploaded": stamp_dt(document.uploaded_at),
        "warnings": extracted.get("warnings") or [],
        "excerpt": extracted.get("excerpt") or "",
        "symbols": symbols,
        "untracked": [symbol for symbol in symbols if symbol not in known],
        "facts": facts[:80],
        "facts_truncated": max(0, len(facts) - 80),
        "sheets": sheets,
        "conversions": conversions[:12],
        "fields": [
            {"name": field, "label": field.replace("_", " "), "value": form_number(suggested[field])}
            for field in SNAPSHOT_FIELDS
        ],
        "instruments": [{"id": item.id, "symbol": item.symbol} for item in instruments],
        "linked_id": document.instrument_id,
        "set_id": document.set_id,
        **_scan_view(extracted, _preview_holdings(document, extracted)),
    }


def set_page(db: Session, upload_set: UploadSet) -> dict:
    from app.services.scan import scan_running, set_scan_running
    from app.services.uploads import combine_matched, holding_kind

    documents = db.scalars(
        select(Document).where(Document.set_id == upload_set.id).order_by(Document.id)
    ).all()
    files = []
    uploaded_rows = []
    matched_source = []
    error_rows = []
    holding_count = 0
    running = set_scan_running(upload_set.id)
    for document in documents:
        extracted = document.extracted or {}
        holdings = extracted.get("holdings") or _preview_holdings(document, extracted)
        view = _scan_view(extracted, holdings)
        running = running or scan_running(document.id) or view["scan_running"]
        holding_count += view["holding_count"]
        files.append(
            {
                "id": document.id,
                "name": document.original_name,
                "status": document.parse_status,
                "error": document.parse_error,
                "rows": view["holding_count"],
                "scanned": view["scan_summary"]["scanned"],
                "unmatched": view["scan_summary"]["unresolved"] + view["scan_summary"]["failed"],
            }
        )
        for row in view["uploaded_rows"]:
            uploaded_rows.append({**row, "file": document.original_name, "document_id": document.id})
        for raw in ((extracted.get("scan") or {}).get("rows") or []):
            matched_source.append(raw)
        for row in view["error_rows"]:
            error_rows.append({**row, "file": document.original_name, "document_id": document.id})
    combined = combine_matched(matched_source)
    market_total = 0.0
    combined_rows = []
    for raw in combined:
        market_value = raw.get("market_value")
        if isinstance(market_value, (int, float)):
            market_total += market_value
        combined_rows.append(
            {
                "symbol": raw.get("symbol") or "",
                "matched_name": raw.get("matched_name") or "",
                "qty": num(raw.get("quantity"), 0) if raw.get("quantity") is not None else "—",
                "live": money(raw.get("live_price"), "INR") if raw.get("live_price") is not None else "—",
                "market_value": money(market_value, "INR") if isinstance(market_value, (int, float)) else "—",
                "quality": raw.get("quality") if raw.get("quality") is not None else "—",
                "trend": TREND_LABELS.get(raw.get("trend") or "", raw.get("trend") or "—"),
                "sources": raw.get("sources") or 1,
            }
        )
    kind = upload_set.kind if upload_set.kind in {"nse", "isin"} else (holding_kind(documents[0]) if documents else "nse")
    return {
        "id": upload_set.id,
        "kind": kind,
        "status": upload_set.status,
        "created": stamp_dt(upload_set.created_at),
        "files": files,
        "file_count": len(files),
        "holding_count": holding_count,
        "uploaded_rows": uploaded_rows,
        "combined_rows": combined_rows,
        "error_rows": error_rows,
        "scan_running": running,
        "market_total": money(market_total, "INR") if combined_rows else "—",
        "matched": len(combined_rows),
    }


def history_page(db: Session) -> list[dict]:
    rows = db.scalars(select(UploadHistory).order_by(UploadHistory.purged_at.desc(), UploadHistory.id.desc())).all()
    return [
        {
            "id": item.id,
            "name": item.original_name,
            "kind": "ISIN" if item.kind == "isin" else "NSE name",
            "status": item.parse_status,
            "size": compact(item.byte_size),
            "uploaded": stamp_dt(item.uploaded_at),
            "purged": stamp_dt(item.purged_at),
            "set_id": item.set_id,
        }
        for item in rows
    ]


def history_item(item: UploadHistory) -> dict:
    extracted = item.extracted or {}
    holdings = extracted.get("holdings") or []
    view = _scan_view(extracted, holdings)
    return {
        "id": item.id,
        "name": item.original_name,
        "kind": item.kind,
        "status": item.parse_status,
        "error": item.parse_error,
        "size": compact(item.byte_size),
        "uploaded": stamp_dt(item.uploaded_at),
        "purged": stamp_dt(item.purged_at),
        "set_id": item.set_id,
        **view,
    }


def _preview_holdings(document: Document, extracted: dict) -> list[dict]:
    saved = extracted.get("holdings") or []
    if saved:
        return saved
    from app.config import UPLOAD_DIR
    from app.services.holdings import holdings_from_workbook

    path = UPLOAD_DIR / document.stored_name
    if path.suffix.lower() not in {".xls", ".xlsx"} or not path.exists():
        return []
    try:
        return holdings_from_workbook(path)
    except Exception:
        return []


def _scan_view(extracted: dict, holdings: list[dict]) -> dict:
    scan = extracted.get("scan") or {}
    rows = []
    file_total = 0.0
    market_total = 0.0
    ahead = behind = 0
    for raw in scan.get("rows") or []:
        file_value = raw.get("file_value")
        market_value = raw.get("market_value")
        gap = raw.get("price_gap")
        if isinstance(file_value, (int, float)):
            file_total += file_value
        if isinstance(market_value, (int, float)):
            market_total += market_value
        if isinstance(gap, (int, float)):
            if gap > 0:
                ahead += 1
            elif gap < 0:
                behind += 1
        score = raw.get("match_score")
        rows.append(
            {
                "index": raw.get("index") if raw.get("index") is not None else len(rows),
                "name": raw.get("name") or raw.get("isin") or "—",
                "isin": raw.get("isin") or "",
                "symbol": raw.get("symbol") or "",
                "matched_name": raw.get("matched_name") or "",
                "weak": isinstance(score, (int, float)) and score < 0.75,
                "qty": num(raw.get("quantity"), 0) if raw.get("quantity") is not None else "—",
                "file_price": money(raw.get("file_price"), "INR") if raw.get("file_price") is not None else "—",
                "live": money(raw.get("live_price"), "INR" if str(raw.get("symbol") or "").endswith((".NS", ".BO")) else "")
                if raw.get("live_price") is not None
                else "—",
                "market_value": money(raw.get("market_value"), "INR") if raw.get("market_value") is not None else "—",
                "gap": signed_ratio(gap),
                "gap_class": ratio_class(gap),
                "quality": raw.get("quality") if raw.get("quality") is not None else "—",
                "trend": TREND_LABELS.get(raw.get("trend") or "", raw.get("trend") or "—"),
                "pattern": raw.get("pattern") or "—",
                "projection": signed_ratio(raw.get("projection")),
                "projection_class": ratio_class(raw.get("projection")),
                "status": raw.get("status") or "",
                "error": raw.get("error") or "",
            }
        )
    scanned = sum(1 for row in rows if row["status"] == "scanned")
    unresolved = sum(1 for row in rows if row["status"] == "unresolved")
    failed = sum(1 for row in rows if row["status"] == "failed")
    gap_total = (market_total / file_total - 1) if file_total else None
    return {
        "holding_count": len(holdings) or int(scan.get("total") or 0),
        "scan_running": scan.get("status") == "running",
        "scan_done": scan.get("status") == "done",
        "scan_progress": f"{scan.get('done') or 0} of {scan.get('total') or 0}",
        "scan_current": scan.get("current") or "",
        "scan_rows": rows,
        "matched_rows": [row for row in rows if row["status"] == "scanned"],
        "error_rows": [row for row in rows if row["status"] in {"unresolved", "failed"}],
        "holding_kind": extracted.get("holding_kind") or ("isin" if holdings and holdings[0].get("kind") == "isin" else "nse"),
        "uploaded_rows": [
            {
                "name": item.get("name") or "—",
                "isin": item.get("isin") or "—",
                "qty": num(item.get("quantity"), 0) if item.get("quantity") is not None else "—",
            }
            for item in holdings
        ],
        "scan_summary": {
            "file_total": money(file_total, "INR") if rows else "—",
            "market_total": money(market_total, "INR") if rows else "—",
            "gap": signed_ratio(gap_total),
            "gap_class": ratio_class(gap_total),
            "ahead": ahead,
            "behind": behind,
            "scanned": scanned,
            "unresolved": unresolved,
            "failed": failed,
        },
    }


def _news_feed(db: Session, instrument_id: int | None = None, limit: int = 12) -> list[dict]:
    query = (
        select(NewsItem, Instrument.symbol, Instrument.name)
        .join(Instrument, Instrument.id == NewsItem.instrument_id)
        .order_by(NewsItem.published_at.desc().nulls_last(), NewsItem.id.desc())
        .limit(limit)
    )
    if instrument_id is not None:
        query = query.where(NewsItem.instrument_id == instrument_id)
    rows = []
    for item, symbol, name in db.execute(query):
        rows.append(
            {
                "symbol": symbol,
                "name": name or symbol,
                "title": item.title,
                "url": item.url,
                "publisher": item.publisher,
                "summary": item.summary,
                "when": stamp_dt(item.published_at) if item.published_at else stamp_dt(item.fetched_at),
            }
        )
    return rows


def holding_book(db: Session) -> dict[str, dict]:
    from app.services.uploads import active_documents

    documents = active_documents(db)
    return book_from_scans(
        [((document.extracted or {}).get("scan") or {}).get("rows") or [] for document in documents]
    )


def book_from_scans(scan_rows: list[list[dict]]) -> dict[str, dict]:
    book: dict[str, dict] = {}
    for rows in scan_rows:
        for row in rows:
            symbol = row.get("symbol") or ""
            quantity = row.get("quantity")
            if not symbol or quantity is None:
                continue
            if symbol not in book:
                item = dict(row)
                item["quantity"] = float(quantity)
                book[symbol] = item
                continue
            book[symbol]["quantity"] = float(book[symbol]["quantity"]) + float(quantity)
            file_value = row.get("file_value")
            if isinstance(file_value, (int, float)):
                prior = book[symbol].get("file_value")
                book[symbol]["file_value"] = (prior if isinstance(prior, (int, float)) else 0) + file_value
    return book


def allocation_from_rows(rows: list[dict]) -> dict:
    held = [row for row in rows if isinstance(row.get("value_n"), (int, float)) and row.get("value_n")]
    by_currency: dict[str, float] = {}
    for row in held:
        currency = row.get("currency") or ""
        by_currency[currency] = by_currency.get(currency, 0) + float(row["value_n"])
    shares = []
    for row in sorted(held, key=lambda item: float(item["value_n"]), reverse=True):
        currency = row.get("currency") or ""
        total = by_currency.get(currency) or 0
        share = float(row["value_n"]) / total if total else 0
        shares.append(
            {
                "symbol": row["symbol"],
                "name": row.get("name") or row["symbol"],
                "value": row.get("value") or money(row["value_n"], currency),
                "share": signed_share(share),
                "share_n": share,
                "width": max(2, round(share * 100)),
            }
        )
    industry = _group_allocation(held, by_currency, "industry", "Unclassified")
    industry_growth = _industry_growth(held)
    holdings_growth = _holding_growth(held)
    return {
        "shares": shares,
        "performance": _group_allocation(held, by_currency, "trend", "—"),
        "industry": industry,
        "charts": {
            "industry_donut": donut_chart(_donut_slices(industry)),
            "industry_growth": hbar_chart(
                [item for item in industry_growth if item.get("growth_n") is not None],
                "20-session growth by industry",
            ),
            "industry_revenue": hbar_chart(
                [
                    {
                        "label": item["label"],
                        "value": item["revenue_n"],
                        "display": item["revenue"],
                    }
                    for item in industry_growth
                    if item.get("revenue_n") is not None
                ],
                "Revenue growth by industry",
            ),
            "holding_growth": column_chart(holdings_growth, "20-session growth of the largest holdings"),
        },
    }


def signed_share(value: float) -> str:
    return f"{value * 100:.1f}%"


def _apply_shares(rows: list[dict], totals: dict[str, float]) -> None:
    for row in rows:
        value = row.get("value_n")
        currency = row.get("currency") or ""
        total = totals.get(currency) or 0
        if isinstance(value, (int, float)) and total:
            share = float(value) / total
            row["share_n"] = share
            row["share"] = signed_share(share)


def _donut_slices(industry: list[dict], limit: int = 8) -> list[dict]:
    ranked = sorted(industry, key=lambda item: item["share_n"], reverse=True)
    top = ranked[:limit]
    rest = ranked[limit:]
    slices = []
    for index, item in enumerate(top):
        slices.append(
            {
                "label": item["label"],
                "value": item["share_n"],
                "share": item["share"],
                "color": PALETTE[index % len(PALETTE)],
            }
        )
    if rest:
        share = sum(item["share_n"] for item in rest)
        slices.append(
            {
                "label": "Other",
                "value": share,
                "share": signed_share(share),
                "color": PALETTE[len(slices) % len(PALETTE)],
            }
        )
    return slices


def _industry_growth(rows: list[dict], limit: int = 10) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row.get("industry") or "Unclassified", []).append(row)
    items = []
    for label, members in groups.items():
        value = sum(float(row["value_n"]) for row in members)
        growth = _weighted(members, "growth_n")
        revenue = _weighted(members, "revenue_growth_n")
        if growth is None and revenue is None:
            continue
        items.append(
            {
                "label": label,
                "value_n": value,
                "growth_n": growth,
                "value": growth if growth is not None else 0,
                "display": signed_ratio(growth) if growth is not None else "—",
                "revenue_n": revenue,
                "revenue": signed_ratio(revenue) if revenue is not None else "—",
            }
        )
    items.sort(key=lambda item: item["value_n"], reverse=True)
    return items[:limit]


def _holding_growth(rows: list[dict], limit: int = 12) -> list[dict]:
    ranked = sorted(rows, key=lambda row: float(row["value_n"]), reverse=True)[:limit]
    items = []
    for row in ranked:
        growth = row.get("growth_n")
        if not isinstance(growth, (int, float)):
            continue
        items.append(
            {
                "label": str(row["symbol"]).replace(".NS", "").replace(".BO", ""),
                "value": float(growth),
                "display": signed_ratio(growth),
            }
        )
    return items


def _weighted(rows: list[dict], field: str) -> float | None:
    total = 0.0
    weight = 0.0
    for row in rows:
        value = row.get(field)
        amount = row.get("value_n")
        if isinstance(value, (int, float)) and isinstance(amount, (int, float)) and amount:
            total += float(value) * float(amount)
            weight += float(amount)
    if not weight:
        return None
    return total / weight


def _group_allocation(rows: list[dict], totals: dict[str, float], field: str, fallback: str) -> list[dict]:
    groups: dict[tuple[str, str], dict] = {}
    for row in rows:
        currency = row.get("currency") or ""
        label = (row.get(field) or "").strip() or fallback
        key = (currency, label)
        group = groups.setdefault(key, {"label": label, "currency": currency, "count": 0, "value_n": 0.0})
        group["count"] += 1
        group["value_n"] += float(row["value_n"])
    items = []
    for group in groups.values():
        total = totals.get(group["currency"]) or 0
        share = group["value_n"] / total if total else 0
        items.append(
            {
                "label": group["label"],
                "count": group["count"],
                "value": money(group["value_n"], group["currency"]),
                "share": signed_share(share),
                "share_n": share,
                "width": max(2, round(share * 100)),
            }
        )
    return sorted(items, key=lambda item: item["share_n"], reverse=True)


def _order_rows(rows: list[dict], sort: str, direction: str) -> list[dict]:
    fields = {
        "value": "value_n",
        "symbol": "symbol",
        "change": "change_n",
        "trend": "trend_n",
        "quality": "quality_n",
        "score": "score_n",
        "projection": "projection_n",
    }
    field = fields[sort]

    def key(row: dict):
        value = row.get(field)
        missing = value is None or value == ""
        if isinstance(value, str):
            folded = value.casefold()
            return (missing, folded if direction == "asc" else "")
        number = float(value) if isinstance(value, (int, float)) else 0.0
        signed = number if direction == "asc" else -number
        return (missing, signed)

    if sort == "symbol" and direction == "desc":
        return sorted(rows, key=lambda row: row["symbol"].casefold(), reverse=True)
    return sorted(rows, key=key)


def research_page(db: Session) -> dict:
    instruments = db.scalars(select(Instrument).order_by(Instrument.symbol)).all()
    queue = []
    for instrument in instruments:
        state, state_class = _review_state(db, instrument)
        if state_class not in {"new", "bad", "soon"}:
            continue
        tech = _latest(db, TechnicalSnapshot, instrument.id)
        latest, _previous = _last_two_bars(db, instrument.id)
        queue.append(
            {
                "symbol": instrument.symbol,
                "name": instrument.name or instrument.symbol,
                "state": state,
                "state_class": state_class,
                "pattern": tech.pattern_label if tech else "—",
                "price": money(latest.close, instrument.currency) if latest else "—",
            }
        )
    entries = db.scalars(
        select(ResearchEntry).order_by(ResearchEntry.researched_on.desc(), ResearchEntry.created_at.desc()).limit(100)
    ).all()
    return {
        "queue": queue,
        "entries": [
            {
                **_research_row(item),
                "symbol": item.instrument.symbol,
                "name": item.instrument.name or item.instrument.symbol,
            }
            for item in entries
        ],
    }


def research_form(db: Session, symbol: str | None) -> dict:
    instruments = db.scalars(select(Instrument).order_by(Instrument.symbol)).all()
    selected = None
    if symbol:
        selected = next((item for item in instruments if item.symbol == symbol.upper()), None)
    preview = None
    if selected:
        preview = _research_preview(db, selected)
    return {
        "instruments": [{"symbol": item.symbol, "name": item.name or item.symbol} for item in instruments],
        "selected": selected.symbol if selected else "",
        "preview": preview,
        "patterns": [{"code": code, "label": label} for code, label in LABELS.items()],
        "today": date.today().isoformat(),
    }


def research_detail(entry: ResearchEntry) -> dict:
    row = _research_row(entry)
    row.update(
        {
            "symbol": entry.instrument.symbol,
            "name": entry.instrument.name or entry.instrument.symbol,
            "currency": entry.instrument.currency or "",
            "price_full": money(entry.price, entry.instrument.currency),
            "prior_full": money(entry.prior_price, entry.instrument.currency) if entry.prior_price is not None else "—",
            "thesis": entry.thesis,
            "risks": entry.risks,
            "pattern_note": entry.pattern_note,
            "detected": LABELS.get(entry.detected_pattern, entry.detected_pattern or "—"),
            "recorded_pattern": LABELS.get(entry.pattern, entry.pattern or "—"),
            "changed": bool(entry.detected_pattern and entry.pattern and entry.detected_pattern != entry.pattern),
            "next_review": stamp_date(entry.next_review_on),
            "written": stamp_dt(entry.created_at),
        }
    )
    return row


def _research_preview(db: Session, instrument: Instrument) -> dict:
    latest, _previous = _last_two_bars(db, instrument.id)
    tech = _latest(db, TechnicalSnapshot, instrument.id)
    history = db.scalars(
        select(ResearchEntry)
        .where(ResearchEntry.instrument_id == instrument.id)
        .order_by(ResearchEntry.researched_on.asc(), ResearchEntry.created_at.asc())
    ).all()
    prior = history[-1] if history else None
    first = history[0] if history else None
    price = latest.close if latest else (prior.price if prior else None)
    if prior and price and prior.price:
        growth_text = f"Since the previous note: {signed_ratio(price / prior.price - 1)}."
        if first and first.id != prior.id and first.price:
            growth_text += f" Since the first note: {signed_ratio(price / first.price - 1)}."
    elif price:
        growth_text = "First note. Growth is recorded from the next review."
    else:
        growth_text = "Enter a price. Growth is calculated when you save."
    return {
        "price": form_number(price),
        "prior": form_number(prior.price) if prior else "",
        "first": form_number(first.price) if first and (not prior or first.id != prior.id) else "",
        "growth_text": growth_text,
        "detected": tech.pattern if tech else "insufficient",
        "detected_label": tech.pattern_label if tech else "Not enough history",
        "detected_notes": tech.pattern_notes if tech else "Refresh prices before relying on a detected pattern.",
        "prior_pattern": LABELS.get(prior.pattern, prior.pattern) if prior else "",
        "next_review": (date.today() + timedelta(days=instrument.review_interval_days or 30)).isoformat(),
        "interval": instrument.review_interval_days or 30,
        "has_price": price is not None,
    }


def _chart(bars: list[PriceBar]) -> str:
    if len(bars) < 2:
        return price_chart([], [])
    frame = pd.DataFrame(
        {
            "date": [bar.bar_date for bar in bars],
            "open": [bar.open for bar in bars],
            "high": [bar.high for bar in bars],
            "low": [bar.low for bar in bars],
            "close": [bar.close for bar in bars],
            "volume": [bar.volume for bar in bars],
        }
    )
    indicated = indicator_frame(frame).iloc[-252:]

    def column(name: str) -> list[float | None]:
        values = []
        for value in indicated[name].tolist():
            if value is None or (isinstance(value, float) and math.isnan(value)) or pd.isna(value):
                values.append(None)
            else:
                values.append(float(value))
        return values

    dates = [value.isoformat() if hasattr(value, "isoformat") else str(value) for value in indicated["date"].tolist()]
    return price_chart(
        dates,
        [
            {"name": "Close", "values": column("close"), "color": "#1a3f66", "width": 2.2},
            {"name": "50-day", "values": column("sma50"), "color": "#2f7eb5", "width": 1.5},
            {"name": "200-day", "values": column("sma200"), "color": "#8aa4bc", "width": 1.5},
        ],
    )


def _fundamental_block(snapshot: FundamentalSnapshot | None) -> dict | None:
    if snapshot is None:
        return None
    raw = snapshot.raw or {}
    sections = raw.get("sections") or []
    balance = next((section for section in sections if section.get("title") == "Balance sheet"), None)
    return {
        "score": snapshot.score,
        "summary": snapshot.summary,
        "source": snapshot.source,
        "source_url": raw.get("url") or "",
        "as_of": stamp_dt(snapshot.as_of),
        "rows": _lines(snapshot, FUND_LINES),
        "factors": snapshot.factors or [],
        "ratios": [{"label": label, "value": value} for label, value in (raw.get("ratios") or {}).items()],
        "insights": raw.get("insights") or {"pros": [], "cons": []},
        "sections": sections,
        "balance": read_balance_sheet(balance),
    }


def _technical_block(snapshot: TechnicalSnapshot | None) -> dict | None:
    if snapshot is None:
        return None
    return {
        "score": snapshot.score,
        "trend": TREND_LABELS.get(snapshot.trend, snapshot.trend),
        "pattern": snapshot.pattern_label or snapshot.pattern,
        "notes": snapshot.pattern_notes,
        "as_of": stamp_dt(snapshot.as_of),
        "rows": _lines(snapshot, TECH_LINES),
        "factors": snapshot.factors or [],
    }


def _lines(snapshot, spec) -> list[dict]:
    rows = []
    for label, attr, kind in spec:
        value = getattr(snapshot, attr)
        if value is None:
            shown = "—"
        elif kind == "ratio":
            shown = signed_ratio(value) if attr == "return_20d" else f"{float(value):.1%}"
        elif kind == "compact":
            shown = compact(value)
        else:
            shown = num(value)
        rows.append({"label": label, "value": shown})
    return rows


def _projection_card(item: Projection, currency: str) -> dict:
    span = item.bull_price - item.bear_price
    def pos(value: float) -> float:
        if span <= 0:
            return 50.0
        return max(0.0, min(100.0, (value - item.bear_price) / span * 100))

    outside = item.spot < item.bear_price or item.spot > item.bull_price
    return {
        "label": HORIZON_LABELS.get(item.horizon_days, f"{item.horizon_days} sessions"),
        "base": money(item.base_price, currency),
        "bear": money(item.bear_price, currency),
        "bull": money(item.bull_price, currency),
        "ret": signed_ratio(item.expected_return),
        "ret_class": ratio_class(item.expected_return),
        "drift": signed_ratio(item.annualized_drift),
        "vol": f"{item.annualized_vol:.1%}",
        "coverage": coverage_label(item.coverage),
        "narrative": item.narrative,
        "base_pos": f"{pos(item.base_price):.1f}",
        "spot_pos": f"{pos(item.spot):.1f}",
        "outside": outside,
        "assumptions": _assumptions(item.assumptions or {}, currency),
    }


def _assumptions(raw: dict, currency: str) -> list[dict]:
    percent_keys = {
        "mu_hist": "Historical drift",
        "mu_fundamental": "Fundamental drift",
        "mu_blended": "Blended drift",
        "pattern_nudge": "Pattern nudge",
        "sigma": "Volatility",
        "hist_weight": "Price-trend weight",
        "fundamental_weight": "Fundamental weight",
        "fair_weight": "Earnings-anchor weight",
    }
    rows = []
    if "lookback_sessions" in raw:
        rows.append({"label": "Lookback", "value": f"{int(raw['lookback_sessions'])} sessions"})
    for key, label in percent_keys.items():
        if raw.get(key) is None:
            continue
        rows.append({"label": label, "value": signed_ratio(raw[key], digits=1)})
    if raw.get("fair_value"):
        rows.append({"label": "Earnings anchor", "value": money(raw["fair_value"], currency)})
    if raw.get("quantile"):
        rows.append({"label": "Band", "value": str(raw["quantile"])})
    if raw.get("fundamental_source"):
        rows.append({"label": "Drift input", "value": str(raw["fundamental_source"])})
    return rows


def _research_row(item: ResearchEntry) -> dict:
    return {
        "id": item.id,
        "date": stamp_date(item.researched_on),
        "price": num(item.price),
        "growth": signed_ratio(item.growth),
        "growth_class": ratio_class(item.growth),
        "since_first": signed_ratio(item.growth_since_first) if item.growth_since_first is not None else "—",
        "since_first_class": ratio_class(item.growth_since_first),
        "pattern": LABELS.get(item.pattern, item.pattern or "—"),
        "action": item.action.replace("_", " ").title(),
        "conviction": item.conviction,
        "show_since_first": item.growth_since_first is not None
        and item.growth is not None
        and abs(item.growth_since_first - item.growth) > 1e-6,
    }


def _document_row(item: Document) -> dict:
    return {
        "id": item.id,
        "name": item.original_name,
        "status": item.parse_status,
        "uploaded": stamp_dt(item.uploaded_at),
    }


def _review_state(db: Session, instrument: Instrument) -> tuple[str, str]:
    latest = db.scalar(
        select(ResearchEntry)
        .where(ResearchEntry.instrument_id == instrument.id)
        .order_by(ResearchEntry.researched_on.desc(), ResearchEntry.created_at.desc())
        .limit(1)
    )
    today = date.today()
    if latest is None:
        return "First note", "new"
    if latest.next_review_on <= today:
        return "Overdue", "bad"
    if latest.next_review_on <= today + timedelta(days=7):
        return "Due soon", "soon"
    return stamp_date(latest.next_review_on), "ok"


def _last_two_bars(db: Session, instrument_id: int) -> tuple[PriceBar | None, PriceBar | None]:
    rows = db.scalars(
        select(PriceBar)
        .where(PriceBar.instrument_id == instrument_id)
        .order_by(PriceBar.bar_date.desc())
        .limit(2)
    ).all()
    latest = rows[0] if rows else None
    previous = rows[1] if len(rows) > 1 else None
    return latest, previous


def _latest(db: Session, model, instrument_id: int):
    return db.scalar(
        select(model).where(model.instrument_id == instrument_id).order_by(model.as_of.desc()).limit(1)
    )


def _latest_projection(db: Session, instrument_id: int, horizon: int) -> Projection | None:
    return db.scalar(
        select(Projection)
        .where(Projection.instrument_id == instrument_id, Projection.horizon_days == horizon)
        .order_by(Projection.as_of.desc())
        .limit(1)
    )


def _projection_set(db: Session, instrument_id: int) -> list[Projection]:
    latest = _latest_projection(db, instrument_id, 90)
    if latest is None:
        return []
    stamp = latest.as_of
    rows = db.scalars(
        select(Projection)
        .where(Projection.instrument_id == instrument_id, Projection.as_of == stamp)
        .order_by(Projection.horizon_days.asc())
    ).all()
    if rows:
        return list(rows)
    return [latest]


def _history(db: Session, model, instrument_id: int, limit: int = 8):
    return db.scalars(
        select(model)
        .where(model.instrument_id == instrument_id)
        .order_by(model.as_of.desc())
        .limit(limit)
    ).all()


def _projection_history(db: Session, instrument_id: int):
    return db.scalars(
        select(Projection)
        .where(Projection.instrument_id == instrument_id, Projection.horizon_days == 90)
        .order_by(Projection.as_of.desc())
        .limit(8)
    ).all()
