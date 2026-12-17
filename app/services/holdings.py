from __future__ import annotations

import math
import re

import pandas as pd

NAME_HEADERS = {
    "isin_description",
    "description",
    "company",
    "company_name",
    "security",
    "security_name",
    "scrip_name",
    "instrument",
    "name",
}
ISIN_HEADERS = {"isin"}
QTY_HEADERS = {"quantity", "qty", "shares", "units", "balance"}
PRICE_HEADERS = {"market_rate", "market_price", "rate", "ltp", "last_price", "price", "close"}
VALUE_HEADERS = {"value_in_rupees", "value", "market_value", "amount", "valuation"}


def holdings_from_workbook(path) -> list[dict]:
    suffix = str(path).lower()
    engine = "xlrd" if suffix.endswith(".xls") and not suffix.endswith(".xlsx") else "openpyxl"
    sheets = pd.read_excel(path, sheet_name=None, engine=engine)
    rows: list[dict] = []
    for frame in sheets.values():
        rows.extend(holdings_from_frame(frame))
    return rows


def holdings_from_frame(frame: pd.DataFrame) -> list[dict]:
    if frame is None or frame.empty:
        return []
    lookup = {_norm(column): column for column in frame.columns}
    name_col = _pick(lookup, NAME_HEADERS)
    if name_col is None:
        return []
    isin_col = _pick(lookup, ISIN_HEADERS)
    qty_col = _pick(lookup, QTY_HEADERS)
    price_col = _pick(lookup, PRICE_HEADERS)
    value_col = _pick(lookup, VALUE_HEADERS)
    # A bare "name" or "price" column without a holding clue is a fundamentals sheet.
    if name_col and _norm(name_col) in {"name", "price"} and isin_col is None and qty_col is None and value_col is None:
        return []

    rows = []
    for record in frame.to_dict(orient="records"):
        name = _text(record.get(name_col))
        if not name or name.lower() in {"total", "grand total", "nan"}:
            continue
        quantity = _float(record.get(qty_col)) if qty_col else None
        file_price = _float(record.get(price_col)) if price_col else None
        file_value = _float(record.get(value_col)) if value_col else None
        if file_value is None and quantity is not None and file_price is not None:
            file_value = quantity * file_price
        isin = _text(record.get(isin_col)) if isin_col else ""
        if isin and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin.upper()):
            isin = isin.upper()
        else:
            isin = isin.upper()
        rows.append(
            {
                "name": name,
                "isin": isin,
                "quantity": quantity,
                "file_price": file_price,
                "file_value": file_value,
            }
        )
    return rows


def _pick(lookup: dict, aliases: set[str]):
    for alias in aliases:
        if alias in lookup:
            return lookup[alias]
    return None


def _norm(header) -> str:
    text = str(header or "").strip().lower().replace("%", "")
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return text


def _text(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    return str(value).strip()


def _float(value) -> float | None:
    from app.services.documents import parse_number

    parsed = parse_number(value)
    if parsed is None:
        return None
    return parsed[0]
