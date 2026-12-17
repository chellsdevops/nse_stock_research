from __future__ import annotations

import re
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from app.services.fundamentals import score_values

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )
}
_SECTION_IDS = (
    ("quarters", "Quarterly results"),
    ("profit-loss", "Profit and loss"),
    ("balance-sheet", "Balance sheet"),
    ("cash-flow", "Cash flow"),
    ("ratios", "Ratio history"),
    ("shareholding", "Shareholding"),
)
_ROW_LIMIT = 12


class CrawlError(Exception):
    pass


def refresh_company_page(db, instrument, force: bool = False) -> None:
    from datetime import date

    from sqlalchemy import select

    from app.models import FundamentalSnapshot

    symbol = instrument.symbol.upper()
    if not symbol.endswith((".NS", ".BO")):
        return
    if not force:
        latest = db.scalar(
            select(FundamentalSnapshot)
            .where(FundamentalSnapshot.instrument_id == instrument.id, FundamentalSnapshot.source == "screener")
            .order_by(FundamentalSnapshot.as_of.desc())
            .limit(1)
        )
        if latest is not None and latest.as_of.date() == date.today() and (latest.raw or {}).get("sections"):
            return
    parsed = fetch_company_page(symbol)
    if parsed is None:
        return
    from app.services.fundamentals import SNAPSHOT_FIELDS, score_values

    prior = db.scalar(
        select(FundamentalSnapshot)
        .where(FundamentalSnapshot.instrument_id == instrument.id)
        .order_by(FundamentalSnapshot.as_of.desc())
        .limit(1)
    )
    merged = {}
    if prior is not None:
        for field in SNAPSHOT_FIELDS:
            value = getattr(prior, field)
            if value is not None:
                merged[field] = value
    merged.update(parsed["values"])
    scored = score_values(merged)
    summary = scored["summary"]
    if parsed["insights"]["pros"] or parsed["insights"]["cons"]:
        summary += " Points below are copied from the company page."
    db.add(
        FundamentalSnapshot(
            instrument_id=instrument.id,
            source=parsed["source"],
            summary=summary,
            score=scored["score"],
            factors=scored["factors"],
            raw={
                "url": parsed["url"],
                "ratios": parsed["ratios"],
                "insights": parsed["insights"],
                "sections": parsed["sections"],
            },
            **scored["values"],
        )
    )
    db.commit()


def fetch_company_page(symbol: str) -> dict | None:
    code = symbol.upper().split(".")[0]
    if symbol.upper().endswith((".NS", ".BO")) and code:
        return _fetch_screener(code)
    return None


def parse_screener_html(html: str, page_url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    ratios = _top_ratios(soup)
    insights = {
        "pros": [item.get_text(" ", strip=True) for item in soup.select("#analysis .pros li") if item.get_text(strip=True)],
        "cons": [item.get_text(" ", strip=True) for item in soup.select("#analysis .cons li") if item.get_text(strip=True)],
    }
    sections = []
    for section_id, title in _SECTION_IDS:
        section = _table_section(soup, section_id, title)
        if section and section["rows"]:
            sections.append(section)
    values = _values_from_page(ratios, sections)
    scored = score_values(values)
    summary = scored["summary"]
    if insights["pros"] or insights["cons"]:
        summary = summary + " Points below are copied from the company page."
    return {
        "source": "screener",
        "url": page_url,
        "values": scored["values"],
        "score": scored["score"],
        "factors": scored["factors"],
        "summary": summary,
        "ratios": ratios,
        "insights": insights,
        "sections": sections,
    }


def _fetch_screener(code: str) -> dict:
    encoded = quote(code, safe="")
    last_error = "The company page did not return readable figures."
    for suffix in ("consolidated/", ""):
        url = f"https://www.screener.in/company/{encoded}/{suffix}"
        try:
            response = requests.get(url, headers=_HEADERS, timeout=25)
        except requests.RequestException as exc:
            last_error = str(exc)
            continue
        if response.status_code != 200 or "top-ratios" not in response.text:
            last_error = f"Company page returned {response.status_code}."
            continue
        parsed = parse_screener_html(response.text, response.url)
        if parsed["values"] or parsed["sections"]:
            return parsed
    raise CrawlError(last_error)


def _top_ratios(soup: BeautifulSoup) -> dict[str, str]:
    ratios = {}
    for item in soup.select("#top-ratios li"):
        name_node = item.select_one(".name")
        name = name_node.get_text(" ", strip=True) if name_node else ""
        value_node = item.select_one(".value") or item.select_one(".number")
        value = value_node.get_text(" ", strip=True) if value_node else ""
        if name and value:
            ratios[name] = value
    return ratios


def _table_section(soup: BeautifulSoup, section_id: str, title: str) -> dict | None:
    section = soup.select_one(f"#{section_id}")
    if section is None:
        return None
    table = section.find("table")
    if table is None:
        return None
    note = ""
    text = section.get_text(" ", strip=True)
    if "Crore" in text or "crore" in text:
        note = "Figures in Rs. crore, except percentages and per-share numbers."
    grid = []
    for tr in table.select("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
        if any(cell for cell in cells):
            grid.append(cells)
    if len(grid) < 2:
        return None
    period_headers = [cell for cell in grid[0][1:] if cell not in {"+", ""}]
    headers = period_headers[-4:]
    if not headers:
        return None
    rows = []
    for cells in grid[1:]:
        label = cells[0].replace("+", "").strip()
        if not label or label.lower().startswith("raw pdf"):
            continue
        period_values = cells[1:]
        if len(period_values) < len(period_headers):
            period_values = period_values + [""] * (len(period_headers) - len(period_values))
        values = period_values[-len(headers):]
        rows.append({"label": label, "values": values})
        if len(rows) >= _ROW_LIMIT:
            break
    return {"title": title, "note": note, "headers": headers, "rows": rows}


def _values_from_page(ratios: dict[str, str], sections: list[dict]) -> dict:
    values: dict[str, float] = {}
    pe = _plain_number(ratios.get("Stock P/E"))
    if pe is not None:
        values["pe"] = pe
    roe = _percent_number(ratios.get("ROE"))
    if roe is not None:
        values["roe"] = roe
    dividend = _percent_number(ratios.get("Dividend Yield"))
    if dividend is not None:
        values["dividend_yield"] = dividend
    market_cap = _crore_number(ratios.get("Market Cap"))
    if market_cap is not None:
        values["market_cap"] = market_cap
    price = _plain_number(ratios.get("Current Price"))
    book = _plain_number(ratios.get("Book Value"))
    if price and book:
        values["pb"] = price / book

    annual = _section(sections, "Profit and loss")
    if annual:
        sales = _row_value(annual, "Sales", crore=True, skip_ttm=True)
        if sales is not None:
            values["revenue"] = sales
        growth = _row_value(annual, "Sales growth", percent=True, skip_ttm=True)
        if growth is not None:
            values["revenue_growth"] = growth
        margin = _row_value(annual, "OPM %", percent=True, skip_ttm=True)
        if margin is not None:
            values["operating_margin"] = margin
        eps = _row_value(annual, "EPS in Rs", skip_ttm=True)
        if eps is None:
            eps = _row_value(annual, "EPS", skip_ttm=True)
        if eps is not None:
            values["eps"] = eps
    return values


def _section(sections: list[dict], title: str) -> dict | None:
    for section in sections:
        if section["title"] == title:
            return section
    return None


def _row_value(section: dict, label: str, crore: bool = False, percent: bool = False, skip_ttm: bool = False) -> float | None:
    headers = list(section.get("headers") or [])
    index = len(headers) - 1
    if skip_ttm:
        for cursor in range(len(headers) - 1, -1, -1):
            if headers[cursor].strip().upper() != "TTM":
                index = cursor
                break
    for row in section.get("rows") or []:
        if row["label"].strip().lower() != label.lower():
            continue
        values = row.get("values") or []
        if index >= len(values):
            return None
        text = values[index]
        if percent or "%" in text:
            return _percent_number(text)
        if crore:
            return _crore_number(text if "cr" in text.lower() else f"{text} Cr")
        return _plain_number(text)
    return None


def _plain_number(text: str | None) -> float | None:
    if not text:
        return None
    cleaned = text.replace("₹", "").replace(",", "").replace("%", "").strip()
    cleaned = cleaned.replace("Cr.", "").replace("Cr", "").strip()
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    if not match:
        return None
    return float(match.group(0))


def _percent_number(text: str | None) -> float | None:
    number = _plain_number(text)
    if number is None:
        return None
    return number / 100.0


def _crore_number(text: str | None) -> float | None:
    number = _plain_number(text)
    if number is None:
        return None
    return number * 10_000_000
