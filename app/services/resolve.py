from __future__ import annotations

import re
from difflib import SequenceMatcher

_LEGAL = re.compile(r"\b(limited|ltd|inc|incorporated|corp|corporation|plc|company|co|pvt|private)\b", re.I)


def normalize_name(value: str) -> str:
    text = (value or "").lower().replace("&", " and ")
    text = text.replace(".", " ")
    text = _LEGAL.sub(" ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def name_score(left: str, right: str) -> float:
    a = normalize_name(left)
    b = normalize_name(right)
    if not a or not b:
        return 0.0
    if a == b or f" {a} " in f" {b} " or f" {b} " in f" {a} ":
        return 0.97
    tokens_a = set(a.split())
    tokens_b = set(b.split())
    overlap = len(tokens_a & tokens_b) / min(len(tokens_a), len(tokens_b))
    ratio = SequenceMatcher(None, a, b).ratio()
    return max(overlap, ratio)


def choose_quote(query: str, quotes: list[dict], prefer_india: bool = False) -> dict | None:
    candidates = []
    for quote in quotes:
        if (quote.get("quoteType") or "EQUITY") not in {"EQUITY", "ETF"}:
            continue
        symbol = str(quote.get("symbol") or "").upper()
        if not symbol:
            continue
        label = quote.get("longname") or quote.get("shortname") or ""
        raw = name_score(query, label)
        stem = symbol.split(".")[0].lower()
        tokens = [token for token in normalize_name(query).split() if token not in {"and", "of", "the"} and len(token) >= 3]
        if symbol.endswith((".NS", ".BO")) and tokens == [stem]:
            raw = max(raw, 0.93)
        if raw < 0.52:
            continue
        candidates.append(
            {
                "symbol": symbol,
                "matched_name": label or symbol,
                "match_score": round(raw, 3),
                "exchange": quote.get("exchDisp") or "",
            }
        )
    if not candidates:
        return None
    indian = [item for item in candidates if item["symbol"].endswith((".NS", ".BO"))]
    pool = indian if prefer_india and indian else candidates

    def rank(item: dict) -> tuple:
        india = 2 if item["symbol"].endswith(".NS") else 1 if item["symbol"].endswith(".BO") else 0
        return (item["match_score"], india)

    return max(pool, key=rank)


def resolve_isin(isin: str) -> dict | None:
    from app.services.exchange import bse_listings, nse_listings

    code = (isin or "").strip().upper().replace(" ", "")
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", code):
        return None
    nse = nse_listings()
    hit = nse[nse["isin"] == code]
    if not hit.empty:
        row = hit.iloc[0]
        return {
            "symbol": f"{row['symbol']}.NS",
            "matched_name": row["name"] or row["symbol"],
            "match_score": 1.0,
            "exchange": "NSE",
        }
    bse = bse_listings()
    hit = bse[bse["isin"] == code]
    if hit.empty:
        return None
    row = hit.iloc[0]
    return {
        "symbol": f"{row['symbol']}.BO",
        "matched_name": row["name"] or row["symbol"],
        "match_score": 1.0,
        "exchange": "BSE",
    }


def resolve_nse(name: str) -> dict | None:
    from app.services.exchange import nse_listings

    token = " ".join((name or "").split())
    if not token:
        return None
    listings = nse_listings()
    symbol = _nse_symbol(token)
    if symbol:
        code = symbol[:-3]
        hit = listings[listings["symbol"] == code]
        if hit.empty:
            return None
        row = hit.iloc[0]
        return {
            "symbol": symbol,
            "matched_name": row["name"] or code,
            "match_score": 1.0,
            "exchange": "NSE",
        }
    best = None
    best_score = 0.0
    for row in listings.itertuples(index=False):
        score = name_score(token, row.name)
        if score > best_score:
            best_score = score
            best = row
    if best is None or best_score < 0.52:
        return None
    return {
        "symbol": f"{best.symbol}.NS",
        "matched_name": best.name or best.symbol,
        "match_score": round(best_score, 3),
        "exchange": "NSE",
    }


def _nse_symbol(name: str) -> str:
    token = name.strip().upper()
    if token.endswith(".NS"):
        token = token[:-3]
    if " " in token or not re.fullmatch(r"[A-Z0-9][A-Z0-9&.-]{0,19}", token):
        return ""
    return f"{token}.NS"


def resolve_listing(name: str, isin: str = "", prefer_india: bool = False) -> dict | None:
    import yfinance as yf

    quotes: list[dict] = []
    seen: set[str] = set()
    for query in _queries(name, isin):
        try:
            search = yf.Search(
                query,
                max_results=8,
                news_count=0,
                lists_count=0,
                include_cb=False,
                raise_errors=False,
            )
            found = list(search.quotes or [])
        except Exception:
            found = []
        for quote in found:
            symbol = str(quote.get("symbol") or "").upper()
            if symbol and symbol not in seen:
                seen.add(symbol)
                quotes.append(quote)
        chosen = choose_quote(name or query, quotes, prefer_india=prefer_india)
        if chosen and (not prefer_india or chosen["symbol"].endswith((".NS", ".BO"))):
            return chosen
    return choose_quote(name, quotes, prefer_india=prefer_india)


def _queries(name: str, isin: str) -> list[str]:
    queries = []
    original = " ".join((name or "").split())
    if original:
        queries.append(original)
    expanded = " ".join(original.replace("&", " and ").split())
    if expanded and expanded.lower() not in {item.lower() for item in queries}:
        queries.append(expanded)
    short = " ".join(_LEGAL.sub(" ", original).split()).strip(" .")
    if short and short.lower() not in {item.lower() for item in queries}:
        queries.append(short)
    tighter = re.sub(r"\b(holdings|industries|industry)\b", " ", short or original, flags=re.I)
    tighter = " ".join(tighter.split())
    if tighter and tighter.lower() not in {item.lower() for item in queries}:
        queries.append(tighter)
    extra = []
    for query in list(queries):
        swapped = query.replace("Hindusthan", "Hindustan").replace("hindusthan", "hindustan")
        if swapped != query:
            extra.append(swapped)
    queries.extend(extra)
    if isin:
        queries.append(isin.strip().upper())
    unique = []
    for query in queries:
        if query and query.lower() not in {item.lower() for item in unique}:
            unique.append(query)
    return unique
