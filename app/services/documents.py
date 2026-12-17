from __future__ import annotations

import math
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from app.services.fundamentals import RATIO_FIELDS, SNAPSHOT_FIELDS

CANON = {
    "symbol": {"symbol", "ticker", "code", "stock", "scrip", "nse_symbol"},
    "period": {"period", "year", "fiscal_year", "fy", "date", "as_of"},
    "revenue": {"revenue", "total_revenue", "sales", "turnover", "net_sales"},
    "eps": {"eps", "earnings_per_share", "diluted_eps", "basic_eps"},
    "pe": {"pe", "p_e", "pe_ratio", "price_earnings", "price_to_earnings"},
    "forward_pe": {"forward_pe", "forward_p_e"},
    "pb": {"pb", "p_b", "price_to_book"},
    "ps": {"ps", "p_s", "price_to_sales"},
    "net_income": {"net_income", "net_profit", "profit", "pat"},
    "revenue_growth": {"revenue_growth", "sales_growth", "growth"},
    "profit_margin": {"profit_margin", "net_margin", "npm"},
    "operating_margin": {"operating_margin", "opm"},
    "roe": {"roe", "return_on_equity"},
    "roa": {"roa", "return_on_assets"},
    "debt_to_equity": {"debt_to_equity", "de", "d_e", "leverage"},
    "current_ratio": {"current_ratio"},
    "free_cash_flow": {"free_cash_flow", "fcf"},
    "dividend_yield": {"dividend_yield", "div_yield", "yield"},
    "beta": {"beta"},
    "market_cap": {"market_cap", "mkt_cap", "market_capitalization"},
    "price": {"price", "close", "ltp", "last"},
}
HEADER_MAP = {alias: canon for canon, aliases in CANON.items() for alias in aliases}

TEXT_RULES = [
    ("pe", re.compile(r"\b(?:P/E|PE ratio|price[-/ ]earnings)\b[^0-9]{0,24}([0-9]+(?:\.[0-9]+)?)", re.I), None),
    ("eps", re.compile(r"\bEPS\b[^0-9\-]{0,24}(-?[0-9]+(?:\.[0-9]+)?)", re.I), None),
    ("roe", re.compile(r"\bROE\b[^0-9\-]{0,24}(-?[0-9]+(?:\.[0-9]+)?)\s*(%?)", re.I), "ratio"),
    ("revenue_growth", re.compile(r"\brevenue growth\b[^0-9\-]{0,24}(-?[0-9]+(?:\.[0-9]+)?)\s*(%?)", re.I), "ratio"),
    (
        "revenue",
        re.compile(
            r"\brevenue\b(?!\s+growth)[^0-9]{0,24}\$?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*([BMK]?)",
            re.I,
        ),
        "money",
    ),
]
SYMBOL_RULE = re.compile(r"\b(?:ticker|symbol|scrip)\b\s*[:\-]\s*([A-Za-z][A-Za-z0-9.\-]{0,14})", re.I)
MAX_ROWS = 100


def parse_upload(path: Path) -> dict:
    suffix = path.suffix.lower()
    if suffix in {".xls", ".xlsx"}:
        return parse_spreadsheet(path)
    if suffix == ".pdf":
        return parse_pdf(path)
    return _empty(f"Unsupported file type {suffix}.")


def parse_spreadsheet(path: Path) -> dict:
    engine = "xlrd" if path.suffix.lower() == ".xls" else "openpyxl"
    sheets = pd.read_excel(path, sheet_name=None, engine=engine)
    facts: list[dict] = []
    symbols: list[str] = []
    stored_sheets = []
    warnings: list[str] = []
    holdings: list[dict] = []
    for name, frame in sheets.items():
        if frame is None or frame.empty:
            warnings.append(f"{name} is empty.")
            continue
        sheet_facts, sheet_symbols = frame_to_facts(frame, origin=f"sheet:{name}")
        facts.extend(sheet_facts)
        symbols.extend(sheet_symbols)
        stored_sheets.append(_sheet_payload(str(name), frame))
        holdings.extend(_holdings(frame))
    return _package(symbols, stored_sheets, facts, "", warnings, holdings)


def parse_pdf(path: Path) -> dict:
    import pdfplumber

    texts: list[str] = []
    facts: list[dict] = []
    symbols: list[str] = []
    sheets = []
    holdings: list[dict] = []
    warnings: list[str] = []
    with pdfplumber.open(path) as pdf:
        for index, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            if text:
                texts.append(text)
            page_facts, page_symbols = facts_from_text(text, origin=f"page {index}")
            facts.extend(page_facts)
            symbols.extend(page_symbols)
            for table_index, table in enumerate(page.extract_tables() or [], start=1):
                frame = _table_frame(table)
                if frame is None or frame.empty:
                    continue
                origin = f"pdf table {index}.{table_index}"
                table_facts, table_symbols = frame_to_facts(frame, origin=origin)
                facts.extend(table_facts)
                symbols.extend(table_symbols)
                sheets.append(_sheet_payload(origin, frame))
                holdings.extend(_holdings(frame))
    excerpt = "\n".join(texts).strip()[:4000]
    if not facts and not sheets and not excerpt:
        warnings.append("No text or tables were found in the PDF.")
    return _package(symbols, sheets, facts, excerpt, warnings, holdings)


def frame_to_facts(frame: pd.DataFrame, origin: str) -> tuple[list[dict], list[str]]:
    renamed = {column: HEADER_MAP.get(_norm_header(column), "") for column in frame.columns}
    working = frame.copy()
    working.columns = [renamed.get(column) or f"col_{i}" for i, column in enumerate(frame.columns)]
    facts: list[dict] = []
    symbols: list[str] = []
    records = working.head(MAX_ROWS).to_dict(orient="records")
    for row_number, record in enumerate(records, start=2):
        raw_symbol = record.get("symbol") if "symbol" in record else None
        symbol = _clean_symbol(raw_symbol)
        if "symbol" in record and raw_symbol not in (None, "") and not (isinstance(raw_symbol, float) and math.isnan(raw_symbol)) and not symbol:
            continue
        if symbol:
            symbols.append(symbol)
        period = _period(record.get("period"))
        for metric in list(SNAPSHOT_FIELDS) + ["net_income", "price"]:
            if metric not in record:
                continue
            parsed = parse_number(record.get(metric))
            if parsed is None:
                continue
            value, unit = parsed
            facts.append(
                {
                    "symbol": symbol,
                    "metric": metric,
                    "value": value,
                    "unit": unit,
                    "period": period,
                    "source": f"{origin} row {row_number}",
                }
            )
    return facts, symbols


def facts_from_text(text: str, origin: str = "text") -> tuple[list[dict], list[str]]:
    if not text:
        return [], []
    symbols = []
    facts = []
    for match in SYMBOL_RULE.finditer(text):
        symbol = _clean_symbol(match.group(1))
        if symbol:
            symbols.append(symbol)
    symbol = symbols[0] if symbols else ""
    for metric, pattern, kind in TEXT_RULES:
        for match in pattern.finditer(text):
            if kind == "money":
                value = _money(match.group(1), match.group(2))
                unit = "USD"
            elif kind == "ratio":
                value = float(match.group(1).replace(",", ""))
                unit = "percent" if (match.group(2) or "").strip() == "%" else "number"
            else:
                value = float(match.group(1).replace(",", ""))
                unit = "number"
            facts.append(
                {
                    "symbol": symbol,
                    "metric": metric,
                    "value": value,
                    "unit": unit,
                    "period": "",
                    "source": origin,
                }
            )
    return facts, symbols


def suggest_fundamentals(extracted: dict | None) -> dict[str, float | None]:
    suggested: dict[str, float | None] = {field: None for field in SNAPSHOT_FIELDS}
    for fact in (extracted or {}).get("facts") or []:
        metric = fact.get("metric")
        if metric not in suggested or fact.get("value") is None:
            continue
        value = float(fact["value"])
        if fact.get("unit") == "percent" and metric in RATIO_FIELDS:
            value = value / 100.0
        suggested[metric] = value
    return suggested


def parse_number(value) -> tuple[float, str] | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return float(value), "number"
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return parse_number(value.item())
        except Exception:
            return None
    raw = str(value).strip()
    if raw == "" or raw.lower() in {"nan", "none", "n/a", "na", "-"}:
        return None
    negative = raw.startswith("(") and raw.endswith(")")
    raw = raw.strip("()")
    unit = "number"
    if raw.endswith("%"):
        unit = "percent"
        raw = raw[:-1]
    suffix = ""
    match = re.fullmatch(r"\s*\$?\s*(-?[0-9][0-9,]*(?:\.[0-9]+)?)\s*([BMK])?\s*", raw, re.I)
    if not match:
        return None
    number = float(match.group(1).replace(",", ""))
    suffix = (match.group(2) or "").upper()
    if suffix == "B":
        number *= 1_000_000_000
        unit = "USD"
    elif suffix == "M":
        number *= 1_000_000
        unit = "USD"
    elif suffix == "K":
        number *= 1_000
        unit = "USD"
    if negative:
        number = -abs(number)
    return number, unit


def _money(number: str, suffix: str) -> float:
    value = float(number.replace(",", ""))
    suffix = (suffix or "").upper()
    if suffix == "B":
        value *= 1_000_000_000
    elif suffix == "M":
        value *= 1_000_000
    elif suffix == "K":
        value *= 1_000
    return value


def _norm_header(header) -> str:
    text = str(header or "").strip().lower().replace("%", "")
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return text


def _clean_symbol(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    text = str(value).strip().upper()
    if text in {"", "NAN", "TOTAL", "NONE"}:
        return ""
    if re.fullmatch(r"[A-Z0-9.^=-]{1,20}", text):
        return text
    return ""


def _period(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()[:10]
    return str(value).strip()[:40]


def _sheet_payload(name: str, frame: pd.DataFrame) -> dict:
    clipped = frame.head(MAX_ROWS)
    columns = [str(column) for column in clipped.columns]
    rows = []
    for record in clipped.to_dict(orient="records"):
        rows.append({str(key): _json_safe(val) for key, val in record.items()})
    return {"name": name, "columns": columns, "rows": rows, "row_count": int(len(frame))}


def _table_frame(table: list) -> pd.DataFrame | None:
    if not table or not table[0]:
        return None
    header = [str(cell or "").strip() or f"col_{i}" for i, cell in enumerate(table[0])]
    body = table[1:] if len(table) > 1 else []
    if not body:
        return None
    width = len(header)
    rows = []
    for row in body:
        padded = list(row or [])
        padded = (padded + [None] * width)[:width]
        if any(cell not in (None, "") for cell in padded):
            rows.append(padded)
    if not rows:
        return None
    return pd.DataFrame(rows, columns=header)


def _json_safe(value):
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return _json_safe(value.item())
        except Exception:
            return str(value)
    return str(value)


def _holdings(frame) -> list[dict]:
    from app.services.holdings import holdings_from_frame

    return holdings_from_frame(frame)


def _package(symbols, sheets, facts, excerpt, warnings, holdings=None) -> dict:
    unique_symbols = []
    for symbol in symbols:
        if symbol and symbol not in unique_symbols:
            unique_symbols.append(symbol)
    status_warnings = list(warnings)
    holding_rows = holdings or []
    if not facts and not sheets and not excerpt and not holding_rows:
        status_warnings.append("Nothing recognizable was extracted.")
    return {
        "symbols": unique_symbols,
        "sheets": sheets,
        "facts": facts[:500],
        "excerpt": excerpt,
        "warnings": status_warnings,
        "holdings": holding_rows,
    }


def _empty(warning: str) -> dict:
    return _package([], [], [], "", [warning])
