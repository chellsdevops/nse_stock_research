from __future__ import annotations

import math

HORIZONS = (30, 90, 180)
HORIZON_LABELS = {
    30: "30 sessions",
    90: "90 sessions",
    180: "180 sessions",
}
METHOD = "lognormal_blend_v1"


def build_projections(
    frame,
    fundamentals: dict | None,
    technicals: dict | None,
    currency: str = "USD",
) -> list[dict]:
    if frame is None or len(frame) < 30:
        return []

    close = frame["close"].astype(float)
    close = close[close > 0]
    if len(close) < 30:
        return []

    spot = float(close.iloc[-1])
    rets = (close / close.shift(1)).apply(math.log).dropna()
    mu_hist = float(rets.mean() * 252) if len(rets) else 0.0
    sigma = float(rets.std(ddof=1) * math.sqrt(252)) if len(rets) > 2 else 0.2
    if math.isnan(sigma) or sigma < 1e-4:
        sigma = 1e-4

    fundamentals = fundamentals or {}
    technicals = technicals or {}
    growth = fundamentals.get("revenue_growth")
    if growth is None:
        mu_fund = 0.05
        fund_source = "5% prior, because revenue growth was missing"
    else:
        mu_fund = _clip(float(growth), -0.15, 0.20)
        fund_source = "revenue growth, clipped to -15%..20%"
    score = fundamentals.get("score")
    if isinstance(score, (int, float)):
        mu_fund += _clip((float(score) - 50) / 50 * 0.02, -0.02, 0.02)

    mu = 0.4 * mu_hist + 0.6 * mu_fund
    pattern = (technicals.get("pattern") or "").lower()
    nudge = 0.0
    if pattern in {"uptrend", "golden_cross", "breakout"}:
        nudge = 0.02
    elif pattern in {"downtrend", "death_cross", "breakdown"}:
        nudge = -0.02
    mu += nudge

    fair = _fair_value(fundamentals)
    coverage = _coverage(len(close), sigma, fundamentals)

    results = []
    for days in HORIZONS:
        fair_weight = 0.15 if days >= 180 else (0.05 if days >= 90 else 0.0)
        if fair is None:
            fair_weight = 0.0
        bear = _blend(_lognormal(spot, mu, sigma, days, -1), fair, fair_weight)
        base = _blend(_lognormal(spot, mu, sigma, days, 0), fair, fair_weight)
        bull = _blend(_lognormal(spot, mu, sigma, days, 1), fair, fair_weight)
        bear, base, bull = sorted((bear, base, bull))
        expected = base / spot - 1 if spot else 0.0
        narrative = _narrative(
            currency=currency or "USD",
            days=days,
            spot=spot,
            bear=bear,
            base=base,
            bull=bull,
            mu=mu,
            sigma=sigma,
            pattern=pattern,
            nudge=nudge,
            fair=fair,
            fair_weight=fair_weight,
            fund_source=fund_source,
        )
        results.append(
            {
                "horizon_days": days,
                "spot": round(spot, 4),
                "bear_price": round(bear, 4),
                "base_price": round(base, 4),
                "bull_price": round(bull, 4),
                "expected_return": expected,
                "annualized_drift": mu,
                "annualized_vol": sigma,
                "coverage": round(coverage, 3),
                "method": METHOD,
                "narrative": narrative,
                "assumptions": {
                    "lookback_sessions": int(len(close)),
                    "hist_weight": 0.4,
                    "fundamental_weight": 0.6,
                    "mu_hist": mu_hist,
                    "mu_fundamental": mu_fund,
                    "mu_blended": mu,
                    "pattern_nudge": nudge,
                    "sigma": sigma,
                    "quantile": "one standard deviation",
                    "fair_value": fair,
                    "fair_weight": fair_weight,
                    "fundamental_source": fund_source,
                    "sessions_per_year": 252,
                },
            }
        )
    return results


def _fair_value(fundamentals: dict) -> float | None:
    eps = fundamentals.get("eps")
    pe = fundamentals.get("pe")
    if not isinstance(eps, (int, float)) or not isinstance(pe, (int, float)):
        return None
    if eps <= 0 or pe <= 0:
        return None
    target_pe = _clip(float(pe), 8, 32)
    return float(eps) * target_pe


def _coverage(sessions: int, sigma: float, fundamentals: dict) -> float:
    history = min(sessions / 252, 1)
    has_fund = 1.0 if fundamentals.get("score") is not None else 0.0
    vol_penalty = min(max(sigma, 0), 0.8) / 0.8 * 0.2
    value = 0.35 + 0.25 * history + 0.15 * has_fund - vol_penalty
    return _clip(value, 0.15, 0.8)


def _lognormal(spot: float, mu: float, sigma: float, days: int, z: float) -> float:
    horizon = days / 252
    mean = math.log(spot) + (mu - 0.5 * sigma * sigma) * horizon
    sd = sigma * math.sqrt(horizon)
    return math.exp(mean + z * sd)


def _blend(statistical: float, fair: float | None, weight: float) -> float:
    if fair is None or weight <= 0:
        return statistical
    return (1 - weight) * statistical + weight * fair


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _narrative(**parts) -> str:
    currency = parts["currency"]
    days = parts["days"]
    spot = parts["spot"]
    base = parts["base"]
    change = base / spot - 1 if spot else 0
    fair_sentence = ""
    if parts["fair"] and parts["fair_weight"]:
        fair_sentence = (
            f" The base and the band are pulled {parts['fair_weight']:.0%} toward "
            f"an earnings anchor of {currency} {parts['fair']:,.2f} "
            f"(trailing EPS times a P/E held between 8 and 32)."
        )
    nudge = parts["nudge"]
    nudge_text = "The pattern does not adjust drift."
    if nudge > 0:
        nudge_text = f"The {parts['pattern'].replace('_', ' ')} pattern adds 2 percentage points to annualized drift."
    elif nudge < 0:
        nudge_text = f"The {parts['pattern'].replace('_', ' ')} pattern subtracts 2 percentage points from annualized drift."
    return (
        f"Over {days} sessions the base case is {currency} {base:,.2f}, "
        f"{change:+.1%} from the last close of {currency} {spot:,.2f}. "
        f"The band {currency} {parts['bear']:,.2f} to {currency} {parts['bull']:,.2f} "
        f"is a one-standard-deviation lognormal range. "
        f"Drift is {parts['mu']:.1%} annualized: 40% recent log-return trend and 60% {parts['fund_source']}. "
        f"Volatility is {parts['sigma']:.1%} annualized. {nudge_text}{fair_sentence} "
        f"This is a research scenario, not a price target or a recommendation."
    )
