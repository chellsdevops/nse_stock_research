from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import yfinance as yf


class MarketDataError(Exception):
    pass


def yahoo_symbol(symbol: str) -> str:
    return _yahoo(symbol)


def _yahoo(symbol: str) -> str:
    text = symbol.strip().upper()
    # Share classes use a hyphen on Yahoo. Exchange suffixes such as .NS stay dotted.
    if "." in text:
        head, tail = text.split(".", 1)
        if tail.isalpha() and len(tail) <= 2 and tail not in {"NS", "BO", "L", "TO", "AX", "HK", "SI", "KS", "TW", "SS", "SZ", "T", "DE", "PA", "AS", "MI", "SW", "BR", "SA", "MX"}:
            return f"{head}-{tail}"
    return text


def fetch_history(symbol: str) -> pd.DataFrame:
    cleaned = (symbol or "").strip().upper()
    if cleaned.endswith(".NS"):
        try:
            return _exchange_history(cleaned, "nse")
        except MarketDataError:
            return _exchange_history(cleaned[:-3] + ".BO", "bse")
    if cleaned.endswith(".BO"):
        return _exchange_history(cleaned, "bse")
    ticker = yf.Ticker(_yahoo(symbol))
    try:
        frame = ticker.history(period="2y", interval="1d", auto_adjust=True, actions=False)
    except Exception as exc:
        raise MarketDataError(f"Price request failed: {exc}") from exc
    if frame is None or frame.empty:
        raise MarketDataError(
            f"No daily prices came back for {symbol}. Use a symbol such as AAPL or RELIANCE.NS."
        )

    frame = frame.rename(columns=str.lower).reset_index()
    date_col = frame.columns[0]
    frame = frame.rename(columns={date_col: "date"})
    frame["date"] = pd.to_datetime(frame["date"]).dt.date
    for column in ("open", "high", "low", "close"):
        if column not in frame:
            raise MarketDataError("The price feed did not include open, high, low, and close.")
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if "volume" not in frame:
        frame["volume"] = 0
    frame["volume"] = pd.to_numeric(frame["volume"], errors="coerce").fillna(0)
    frame = frame.dropna(subset=["close", "date"])
    frame = frame[frame["close"] > 0]
    if frame.empty:
        raise MarketDataError(f"Prices for {symbol} were empty after cleaning.")
    return frame[["date", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def _exchange_history(symbol: str, exchange: str) -> pd.DataFrame:
    from app.services.exchange import ExchangeDataError, bse_history, nse_history

    try:
        frame = nse_history(symbol) if exchange == "nse" else bse_history(symbol)
    except ExchangeDataError as exc:
        raise MarketDataError(str(exc)) from exc
    if frame is None or frame.empty:
        raise MarketDataError(f"No daily prices came back for {symbol}.")
    return frame


def fetch_profile_and_fundamentals(symbol: str) -> tuple[dict, dict]:
    ticker = yf.Ticker(_yahoo(symbol))
    info: dict = {}
    try:
        raw = ticker.info
        if isinstance(raw, dict):
            info = raw
    except Exception:
        info = {}
    fast: dict = {}
    try:
        raw_fast = ticker.fast_info
        fast = _fast_dict(raw_fast)
    except Exception:
        fast = {}
    return info, fast


def _fast_dict(raw) -> dict:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    keys = ("last_price", "market_cap", "currency", "exchange", "year_high", "year_low")
    out = {}
    for key in keys:
        try:
            out[key] = getattr(raw, key)
        except Exception:
            continue
    return out


def bar_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return pd.to_datetime(value).date()
