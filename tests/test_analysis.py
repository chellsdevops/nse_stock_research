import math

import pandas as pd

from app.services.fundamentals import normalize_yahoo, score_values, score_yahoo
from app.services.projection import build_projections
from app.services.technicals import compute_technicals


def frame_from_close(values):
    close = pd.Series(values, dtype=float)
    return pd.DataFrame(
        {
            "date": list(pd.date_range("2023-01-02", periods=len(close), freq="B").date),
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": 1_000_000,
        }
    )


def test_rising_series_is_a_breakout_with_a_high_trend_score():
    result = compute_technicals(frame_from_close([100 + i * 0.4 for i in range(260)]))
    assert result["pattern"] == "breakout"
    assert result["trend"] == "up"
    assert result["values"]["rsi_14"] > 70
    assert result["score"] >= 55
    assert result["values"]["sma_50"] < result["values"]["close"]


def test_falling_series_is_a_breakdown_with_a_low_trend_score():
    result = compute_technicals(frame_from_close([200 - i * 0.4 for i in range(260)]))
    assert result["pattern"] == "breakdown"
    assert result["trend"] == "down"
    assert result["values"]["rsi_14"] < 30
    assert result["score"] <= 45


def test_flat_series_is_a_range():
    result = compute_technicals(frame_from_close([50.0] * 80))
    assert result["pattern"] == "range"
    assert result["score"] is None or 0 <= result["score"] <= 100


def test_short_history_is_not_forced_into_a_pattern():
    result = compute_technicals(frame_from_close([10, 11, 12, 13]))
    assert result["pattern"] == "insufficient"
    assert result["score"] is None


def test_projection_band_is_ordered_and_explained():
    frame = frame_from_close([100 + math.sin(i / 4) + i * 0.05 for i in range(320)])
    technicals = compute_technicals(frame)
    fund = score_values({"revenue_growth": 0.08, "eps": 6, "pe": 18, "roe": 0.2, "profit_margin": 0.16})
    projections = build_projections(frame, {**fund["values"], "score": fund["score"]}, technicals, currency="USD")
    assert [item["horizon_days"] for item in projections] == [30, 90, 180]
    for item in projections:
        assert item["bear_price"] <= item["base_price"] <= item["bull_price"]
        assert item["bear_price"] > 0
        assert 0.15 <= item["coverage"] <= 0.8
        assert "research scenario" in item["narrative"]
        assert item["assumptions"]["hist_weight"] == 0.4


def test_empty_fundamentals_are_not_scored_as_zero():
    scored = score_values({})
    assert scored["score"] is None
    assert "blank" in scored["summary"]


def test_yahoo_debt_ratio_is_scaled_and_a_healthy_profile_scores_well():
    assert normalize_yahoo({"debtToEquity": 40, "dividendYield": 0.5})["debt_to_equity"] == 0.4
    assert normalize_yahoo({"debtToEquity": 40, "dividendYield": 0.5})["dividend_yield"] == 0.005
    scored = score_yahoo(
        {
            "trailingPE": 18,
            "returnOnEquity": 0.2,
            "profitMargins": 0.18,
            "revenueGrowth": 0.12,
            "debtToEquity": 40,
            "currentRatio": 1.8,
            "freeCashflow": 1000,
        }
    )
    assert scored["score"] >= 75
    assert scored["values"]["debt_to_equity"] == 0.4
