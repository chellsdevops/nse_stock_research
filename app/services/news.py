from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import NewsItem


def articles_from_yahoo(payload: list | None) -> list[dict]:
    articles = []
    seen = set()
    for entry in payload or []:
        content = entry.get("content") if isinstance(entry, dict) else None
        if not isinstance(content, dict):
            content = entry if isinstance(entry, dict) else {}
        title = str(content.get("title") or "").strip()
        url = _url(content)
        if not title or not url or url in seen:
            continue
        seen.add(url)
        publisher = content.get("provider") or content.get("publisher") or ""
        if isinstance(publisher, dict):
            publisher = publisher.get("displayName") or publisher.get("name") or ""
        summary = str(content.get("summary") or content.get("description") or "").strip()
        articles.append(
            {
                "title": title[:300],
                "url": url[:500],
                "publisher": str(publisher or "")[:120],
                "summary": summary[:500],
                "published_at": _when(content.get("pubDate") or content.get("displayTime")),
            }
        )
        if len(articles) >= 5:
            break
    return articles


def fetch_news(symbol: str) -> list[dict]:
    import yfinance as yf

    try:
        payload = yf.Ticker(symbol).get_news(count=5)
    except Exception:
        return []
    return articles_from_yahoo(payload if isinstance(payload, list) else [])


def replace_news(db: Session, instrument_id: int, articles: list[dict]) -> None:
    db.execute(delete(NewsItem).where(NewsItem.instrument_id == instrument_id))
    for article in articles:
        db.add(NewsItem(instrument_id=instrument_id, **article))


def _url(content: dict) -> str:
    for key in ("canonicalUrl", "clickThroughUrl", "previewUrl"):
        value = content.get(key)
        if isinstance(value, dict):
            value = value.get("url")
        if isinstance(value, str) and value.startswith("http"):
            return value
    link = content.get("link") or content.get("url")
    if isinstance(link, str) and link.startswith("http"):
        return link
    return ""


def _when(value) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        stamp = float(value)
        if stamp > 10_000_000_000:
            stamp = stamp / 1000
        return datetime.fromtimestamp(stamp, tz=timezone.utc)
    text = str(value).strip()
    if text.isdigit():
        return _when(int(text))
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed
