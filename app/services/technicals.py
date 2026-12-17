from __future__ import annotations

import math

import pandas as pd

from app.services.patterns import detect_pattern


def _finite(value) -> float | None:
    if value is None or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    return float(value)


def indicator_frame(frame: pd.DataFrame) -> pd.DataFrame:
    df = frame.copy()
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    volume = df["volume"].astype(float) if "volume" in df else pd.Series(0, index=df.index)

    df["sma20"] = close.rolling(20).mean()
    df["sma50"] = close.rolling(50).mean()
    df["sma200"] = close.rolling(200).mean()
    df["ema12"] = close.ewm(span=12, adjust=False).mean()
    df["ema26"] = close.ewm(span=26, adjust=False).mean()
    df["macd"] = df["ema12"] - df["ema26"]
    df["macd_signal"] = df["macd"].ewm(span=9, adjust=False).mean()
    df["macd_hist"] = df["macd"] - df["macd_signal"]

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, math.nan)
    rsi = 100 - (100 / (1 + rs))
    rsi = rsi.mask((avg_loss == 0) & (avg_gain > 0), 100)
    rsi = rsi.mask((avg_gain == 0) & (avg_loss == 0), 50)
    df["rsi14"] = rsi

    mid = df["sma20"]
    std = close.rolling(20).std(ddof=0)
    df["bb_middle"] = mid
    df["bb_upper"] = mid + 2 * std
    df["bb_lower"] = mid - 2 * std

    prev_close = close.shift(1)
    true_range = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    df["atr14"] = true_range.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    df["vol20"] = volume.rolling(20).mean()
    df["vol50"] = volume.rolling(50).mean()
    return df


def compute_technicals(frame: pd.DataFrame) -> dict:
    pattern = detect_pattern(frame)
    if frame is None or len(frame) < 30:
        return {
            "values": {},
            "score": None,
            "factors": [],
            "trend": "sideways",
            "pattern": pattern["code"],
            "pattern_label": pattern["label"],
            "pattern_notes": pattern["notes"],
        }

    df = indicator_frame(frame)
    last = df.iloc[-1]
    close = _finite(last["close"])
    sma20 = _finite(last["sma20"])
    sma50 = _finite(last["sma50"])
    sma200 = _finite(last["sma200"])
    rsi = _finite(last["rsi14"])
    macd_hist = _finite(last["macd_hist"])
    vol20 = _finite(last["vol20"])
    vol50 = _finite(last["vol50"])
    volume_ratio = (vol20 / vol50) if vol20 is not None and vol50 not in (None, 0) else None

    return_20d = None
    if len(df) > 21 and _finite(df["close"].iloc[-21]) not in (None, 0) and close is not None:
        return_20d = close / float(df["close"].iloc[-21]) - 1

    trend = _trend(df, close, sma50, sma200)
    factors, score = _score(
        close=close,
        sma50=sma50,
        sma200=sma200,
        rsi=rsi,
        macd_hist=macd_hist,
        volume_ratio=volume_ratio,
        trend=trend,
    )

    support = _finite(df["low"].iloc[-20:].min()) if len(df) >= 20 else _finite(df["low"].min())
    resistance = _finite(df["high"].iloc[-20:].max()) if len(df) >= 20 else _finite(df["high"].max())

    values = {
        "close": close,
        "sma_20": sma20,
        "sma_50": sma50,
        "sma_200": sma200,
        "ema_12": _finite(last["ema12"]),
        "ema_26": _finite(last["ema26"]),
        "rsi_14": rsi,
        "macd": _finite(last["macd"]),
        "macd_signal": _finite(last["macd_signal"]),
        "macd_hist": macd_hist,
        "bb_upper": _finite(last["bb_upper"]),
        "bb_middle": _finite(last["bb_middle"]),
        "bb_lower": _finite(last["bb_lower"]),
        "atr_14": _finite(last["atr14"]),
        "support": support,
        "resistance": resistance,
        "volume_ratio": volume_ratio,
        "return_20d": return_20d,
    }
    return {
        "values": values,
        "score": score,
        "factors": factors,
        "trend": trend,
        "pattern": pattern["code"],
        "pattern_label": pattern["label"],
        "pattern_notes": pattern["notes"],
    }


def _trend(df: pd.DataFrame, close: float | None, sma50: float | None, sma200: float | None) -> str:
    if close is None or sma50 is None:
        return "sideways"
    slope_up = True
    if len(df) >= 10 and pd.notna(df["sma50"].iloc[-10]):
        slope_up = float(df["sma50"].iloc[-1]) >= float(df["sma50"].iloc[-10])
    if sma200 is not None and close > sma50 > sma200:
        return "up"
    if sma200 is not None and close < sma50 < sma200:
        return "down"
    if sma200 is None and close > sma50 and slope_up:
        return "up"
    if sma200 is None and close < sma50 and not slope_up:
        return "down"
    return "sideways"


def _score(*, close, sma50, sma200, rsi, macd_hist, volume_ratio, trend: str) -> tuple[list, int | None]:
    parts: list[tuple[str, str, str, float, float]] = []

    def add(label: str, detail: str, mark: str, weight: float, ratio: float) -> None:
        parts.append((label, detail, mark, weight, ratio))

    if close is not None and sma200 is not None and sma200 != 0:
        gap = close / sma200 - 1
        if close > sma200:
            add("200-day average", f"{gap:.1%} above the 200-day average", "good", 25, 1)
        else:
            add("200-day average", f"{abs(gap):.1%} below the 200-day average", "poor", 25, 0)

    if close is not None and sma50 is not None and sma50 != 0:
        gap = close / sma50 - 1
        if close > sma50:
            add("50-day average", f"{gap:.1%} above the 50-day average", "good", 20, 1)
        else:
            add("50-day average", f"{abs(gap):.1%} below the 50-day average", "poor", 20, 0)

    if sma50 is not None and sma200 is not None:
        if sma50 > sma200:
            add("Average stack", "50-day average is above the 200-day average", "good", 20, 1)
        else:
            add("Average stack", "50-day average is below the 200-day average", "poor", 20, 0)

    if macd_hist is not None:
        if macd_hist > 0:
            add("MACD", "MACD histogram is positive", "good", 15, 1)
        elif macd_hist < 0:
            add("MACD", "MACD histogram is negative", "poor", 15, 0)
        else:
            add("MACD", "MACD histogram is flat", "mid", 15, 0.5)

    if rsi is not None:
        if 45 <= rsi <= 65:
            ratio, mark = (1.0, "good") if trend == "up" else (0.6, "mid")
            detail = f"RSI {rsi:.1f} is in the middle of the range"
        elif 30 <= rsi < 45:
            ratio, mark, detail = 0.75, "mid", f"RSI {rsi:.1f} is a pullback zone"
        elif rsi < 30:
            ratio, mark, detail = 0.55, "mid", f"RSI {rsi:.1f} is washed out"
        elif 65 < rsi <= 75:
            ratio, mark, detail = 0.7, "mid", f"RSI {rsi:.1f} is strong"
        else:
            ratio, mark, detail = 0.35, "poor", f"RSI {rsi:.1f} is extended"
        add("RSI", detail, mark, 12, ratio)

    if volume_ratio is not None:
        if volume_ratio > 1.1 and trend == "up":
            add("Volume", f"20-day volume is {volume_ratio:.2f}× the 50-day average", "good", 8, 1)
        elif volume_ratio > 1.1 and trend == "down":
            add("Volume", f"20-day volume is {volume_ratio:.2f}× the 50-day average on a downtrend", "poor", 8, 0.3)
        else:
            add("Volume", f"20-day volume is {volume_ratio:.2f}× the 50-day average", "mid", 8, 0.55)

    if not parts:
        return [], None

    weight_sum = sum(item[3] for item in parts)
    score = round(100 * sum(item[3] * item[4] for item in parts) / weight_sum)
    factors = [
        {"label": label, "detail": detail, "mark": mark}
        for label, detail, mark, _weight, _ratio in parts
    ]
    return factors, int(max(0, min(100, score)))
