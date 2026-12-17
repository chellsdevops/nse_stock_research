from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import FundamentalSnapshot, Instrument, PriceBar, Projection, TechnicalSnapshot, utcnow
from app.services.fundamentals import score_yahoo, yahoo_profile
from app.services.market import MarketDataError, bar_date, fetch_history, fetch_profile_and_fundamentals
from app.services.projection import build_projections
from app.services.technicals import compute_technicals


def refresh_instrument(db: Session, instrument: Instrument) -> dict:
    frame = fetch_history(instrument.symbol)
    info, fast = fetch_profile_and_fundamentals(instrument.symbol)
    _apply_profile(instrument, yahoo_profile(info, fast))

    db.execute(delete(PriceBar).where(PriceBar.instrument_id == instrument.id))
    for row in frame.itertuples(index=False):
        db.add(
            PriceBar(
                instrument_id=instrument.id,
                bar_date=bar_date(row.date),
                open=float(row.open) if row.open == row.open else float(row.close),
                high=float(row.high) if row.high == row.high else float(row.close),
                low=float(row.low) if row.low == row.low else float(row.close),
                close=float(row.close),
                volume=int(row.volume or 0),
            )
        )

    stamp = utcnow()
    scored = score_yahoo(info)
    if not scored["values"]:
        scored["summary"] = (
            "Prices were saved, but the feed did not return fundamental figures. "
            "You can still record them from an uploaded workbook or PDF."
        )
    db.add(
        FundamentalSnapshot(
            instrument_id=instrument.id,
            as_of=stamp,
            source="yahoo",
            summary=scored["summary"],
            score=scored["score"],
            factors=scored["factors"],
            raw=scored.get("raw") or {},
            **scored["values"],
        )
    )

    technicals = compute_technicals(frame)
    db.add(
        TechnicalSnapshot(
            instrument_id=instrument.id,
            as_of=stamp,
            trend=technicals["trend"],
            pattern=technicals["pattern"],
            pattern_label=technicals["pattern_label"],
            pattern_notes=technicals["pattern_notes"],
            score=technicals["score"],
            factors=technicals["factors"],
            **technicals["values"],
        )
    )

    fund_for_projection = dict(scored["values"])
    fund_for_projection["score"] = scored["score"]
    projections = build_projections(
        frame,
        fund_for_projection,
        technicals,
        currency=instrument.currency or "USD",
    )
    if not projections:
        raise MarketDataError("Not enough history to build a projection. At least 30 sessions are required.")
    for item in projections:
        db.add(Projection(instrument_id=instrument.id, as_of=stamp, **item))

    instrument.refreshed_at = utcnow()
    return {
        "bars": int(len(frame)),
        "fund_score": scored["score"],
        "tech_score": technicals["score"],
    }


def _apply_profile(instrument: Instrument, profile: dict) -> None:
    if profile.get("name"):
        instrument.name = profile["name"][:200]
    elif not instrument.name:
        instrument.name = instrument.symbol
    for field in ("sector", "industry", "exchange", "currency"):
        value = profile.get(field)
        if value:
            setattr(instrument, field, value[:160])
