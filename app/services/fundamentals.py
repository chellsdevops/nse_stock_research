from __future__ import annotations

YAHOO_KEYS = (
    "trailingPE",
    "forwardPE",
    "priceToBook",
    "priceToSalesTrailing12Months",
    "trailingEps",
    "totalRevenue",
    "revenueGrowth",
    "profitMargins",
    "operatingMargins",
    "returnOnEquity",
    "returnOnAssets",
    "debtToEquity",
    "currentRatio",
    "freeCashflow",
    "dividendYield",
    "beta",
    "marketCap",
    "longName",
    "shortName",
    "sector",
    "industry",
    "exchange",
    "currency",
)

RATIO_FIELDS = {
    "revenue_growth",
    "profit_margin",
    "operating_margin",
    "roe",
    "roa",
    "dividend_yield",
}

SNAPSHOT_FIELDS = (
    "market_cap",
    "pe",
    "forward_pe",
    "pb",
    "ps",
    "eps",
    "revenue",
    "revenue_growth",
    "profit_margin",
    "operating_margin",
    "roe",
    "roa",
    "debt_to_equity",
    "current_ratio",
    "free_cash_flow",
    "dividend_yield",
    "beta",
)


def _num(info: dict, key: str) -> float | None:
    value = info.get(key)
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return float(value)
    return None


def normalize_yahoo(info: dict | None) -> dict:
    info = info or {}
    debt = _num(info, "debtToEquity")
    # Yahoo reports debt/equity as a percent (150 means 1.5x).
    if debt is not None and debt > 5:
        debt = debt / 100.0
    dividend = _num(info, "dividendYield")
    if dividend is not None and dividend > 0.25:
        dividend = dividend / 100.0
    return {
        "market_cap": _num(info, "marketCap"),
        "pe": _num(info, "trailingPE"),
        "forward_pe": _num(info, "forwardPE"),
        "pb": _num(info, "priceToBook"),
        "ps": _num(info, "priceToSalesTrailing12Months"),
        "eps": _num(info, "trailingEps"),
        "revenue": _num(info, "totalRevenue"),
        "revenue_growth": _num(info, "revenueGrowth"),
        "profit_margin": _num(info, "profitMargins"),
        "operating_margin": _num(info, "operatingMargins"),
        "roe": _num(info, "returnOnEquity"),
        "roa": _num(info, "returnOnAssets"),
        "debt_to_equity": debt,
        "current_ratio": _num(info, "currentRatio"),
        "free_cash_flow": _num(info, "freeCashflow"),
        "dividend_yield": dividend,
        "beta": _num(info, "beta"),
    }


def yahoo_profile(info: dict | None, fast: dict | None = None) -> dict:
    info = info or {}
    fast = fast or {}
    name = info.get("longName") or info.get("shortName") or fast.get("shortName")
    return {
        "name": name if isinstance(name, str) else None,
        "sector": info.get("sector") if isinstance(info.get("sector"), str) else None,
        "industry": info.get("industry") if isinstance(info.get("industry"), str) else None,
        "exchange": _text(info.get("exchange")) or _text(fast.get("exchange")),
        "currency": _text(info.get("currency")) or _text(fast.get("currency")),
    }


def _text(value) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def score_values(values: dict | None) -> dict:
    values = {key: values.get(key) if values else None for key in SNAPSHOT_FIELDS}
    parts: list[tuple[str, str, str, float, float]] = []

    def add(label: str, detail: str, mark: str, weight: float, ratio: float) -> None:
        parts.append((label, detail, mark, weight, max(0.0, min(1.0, ratio))))

    pe = values.get("pe")
    if pe is not None and pe > 0:
        if 8 <= pe <= 25:
            add("Valuation", f"Trailing P/E is {pe:.1f}", "good", 15, 1)
        elif 5 <= pe < 8 or 25 < pe <= 40:
            add("Valuation", f"Trailing P/E is {pe:.1f}", "mid", 15, 0.55)
        else:
            add("Valuation", f"Trailing P/E is {pe:.1f}", "poor", 15, 0.2)

    roe = values.get("roe")
    if roe is not None:
        if roe >= 0.15:
            add("Return on equity", f"ROE is {roe:.1%}", "good", 16, 1)
        elif roe >= 0.08:
            add("Return on equity", f"ROE is {roe:.1%}", "mid", 16, 0.65)
        elif roe > 0:
            add("Return on equity", f"ROE is {roe:.1%}", "mid", 16, 0.35)
        else:
            add("Return on equity", f"ROE is {roe:.1%}", "poor", 16, 0)

    margin = values.get("profit_margin")
    if margin is not None:
        if margin >= 0.15:
            add("Profit margin", f"Profit margin is {margin:.1%}", "good", 14, 1)
        elif margin >= 0.05:
            add("Profit margin", f"Profit margin is {margin:.1%}", "mid", 14, 0.6)
        elif margin >= 0:
            add("Profit margin", f"Profit margin is {margin:.1%}", "mid", 14, 0.3)
        else:
            add("Profit margin", f"Profit margin is {margin:.1%}", "poor", 14, 0)

    growth = values.get("revenue_growth")
    if growth is not None:
        if growth >= 0.10:
            add("Revenue growth", f"Revenue growth is {growth:.1%}", "good", 15, 1)
        elif growth >= 0:
            add("Revenue growth", f"Revenue growth is {growth:.1%}", "mid", 15, 0.65)
        elif growth >= -0.05:
            add("Revenue growth", f"Revenue growth is {growth:.1%}", "poor", 15, 0.3)
        else:
            add("Revenue growth", f"Revenue growth is {growth:.1%}", "poor", 15, 0)

    debt = values.get("debt_to_equity")
    if debt is not None:
        if debt < 0.5:
            add("Leverage", f"Debt to equity is {debt:.2f}", "good", 14, 1)
        elif debt < 1:
            add("Leverage", f"Debt to equity is {debt:.2f}", "mid", 14, 0.7)
        elif debt < 2:
            add("Leverage", f"Debt to equity is {debt:.2f}", "poor", 14, 0.35)
        else:
            add("Leverage", f"Debt to equity is {debt:.2f}", "poor", 14, 0.1)

    current = values.get("current_ratio")
    if current is not None:
        if current >= 1.5:
            add("Liquidity", f"Current ratio is {current:.2f}", "good", 12, 1)
        elif current >= 1:
            add("Liquidity", f"Current ratio is {current:.2f}", "mid", 12, 0.7)
        else:
            add("Liquidity", f"Current ratio is {current:.2f}", "poor", 12, 0.25)

    fcf = values.get("free_cash_flow")
    if fcf is not None:
        if fcf > 0:
            add("Free cash flow", "Free cash flow is positive", "good", 14, 1)
        else:
            add("Free cash flow", "Free cash flow is not positive", "poor", 14, 0.15)

    populated = {key: value for key, value in values.items() if value is not None}
    if not parts:
        summary = "No fundamental figures were available. Quality is left blank rather than scored as a failure."
        return {"values": populated, "score": None, "factors": [], "summary": summary}

    weight = sum(item[3] for item in parts)
    score = int(round(100 * sum(item[3] * item[4] for item in parts) / weight))
    factors = [{"label": a, "detail": b, "mark": c} for a, b, c, _w, _r in parts]
    strengths = [item["label"].lower() for item in factors if item["mark"] == "good"]
    pressures = [item["label"].lower() for item in factors if item["mark"] == "poor"]
    bits = [f"Quality score is {score} of 100 from the figures that were present."]
    if strengths:
        bits.append("Stronger: " + ", ".join(strengths) + ".")
    if pressures:
        bits.append("Weaker: " + ", ".join(pressures) + ".")
    return {"values": populated, "score": score, "factors": factors, "summary": " ".join(bits)}


def score_yahoo(info: dict | None) -> dict:
    scored = score_values(normalize_yahoo(info))
    raw = {}
    for key in YAHOO_KEYS:
        if not info or key not in info:
            continue
        value = info.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            raw[key] = value
    scored["raw"] = raw
    return scored
