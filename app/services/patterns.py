from __future__ import annotations

import pandas as pd

LABELS = {
    "golden_cross": "Golden cross",
    "death_cross": "Death cross",
    "breakout": "Breakout",
    "breakdown": "Breakdown",
    "uptrend": "Uptrend",
    "downtrend": "Downtrend",
    "range": "Range",
    "chop": "Chop",
    "insufficient": "Not enough history",
    "other": "Other",
}


def detect_pattern(frame: pd.DataFrame) -> dict:
    """Classify the latest price structure with an explicit rule."""
    if frame is None or len(frame) < 40 or "close" not in frame:
        return _result(
            "insufficient",
            "Fewer than 40 sessions are stored, so no pattern is assigned.",
        )

    close = frame["close"].astype(float)
    high = frame["high"].astype(float) if "high" in frame else close
    low = frame["low"].astype(float) if "low" in frame else close
    sma50 = close.rolling(50).mean()
    sma200 = close.rolling(200).mean()

    if len(frame) >= 205 and pd.notna(sma50.iloc[-1]) and pd.notna(sma200.iloc[-6]):
        previous = float(sma50.iloc[-6] - sma200.iloc[-6])
        current = float(sma50.iloc[-1] - sma200.iloc[-1])
        if previous <= 0 < current:
            return _result(
                "golden_cross",
                "The 50-day average crossed above the 200-day average within the last five sessions.",
            )
        if previous >= 0 > current:
            return _result(
                "death_cross",
                "The 50-day average crossed below the 200-day average within the last five sessions.",
            )

    last = float(close.iloc[-1])
    prior_high = float(high.iloc[-21:-1].max()) if len(frame) >= 21 else float(high.iloc[:-1].max())
    prior_low = float(low.iloc[-21:-1].min()) if len(frame) >= 21 else float(low.iloc[:-1].min())
    sma50_last = float(sma50.iloc[-1]) if pd.notna(sma50.iloc[-1]) else None
    sma200_last = float(sma200.iloc[-1]) if pd.notna(sma200.iloc[-1]) else None

    if sma50_last is not None and last > prior_high and last > sma50_last:
        return _result(
            "breakout",
            "Close is above the prior 20-session high and above the 50-day average.",
        )
    if sma50_last is not None and last < prior_low and last < sma50_last:
        return _result(
            "breakdown",
            "Close is below the prior 20-session low and below the 50-day average.",
        )
    if sma50_last is not None and sma200_last is not None:
        if last > sma50_last > sma200_last:
            return _result(
                "uptrend",
                "Close sits above a rising stack of the 50-day and 200-day averages.",
            )
        if last < sma50_last < sma200_last:
            return _result(
                "downtrend",
                "Close sits below a falling stack of the 50-day and 200-day averages.",
            )

    window = frame.iloc[-40:]
    mean_close = float(window["close"].mean()) or 1.0
    width = (float(window["high"].max()) - float(window["low"].min())) / mean_close
    if width < 0.08:
        return _result(
            "range",
            "The last 40 sessions span less than 8% from low to high, with no break or stacked trend.",
        )

    return _result(
        "chop",
        "No cross, break, or stacked-average trend is in place.",
    )


def _result(code: str, notes: str) -> dict:
    return {"code": code, "label": LABELS.get(code, code), "notes": notes}
