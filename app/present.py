from __future__ import annotations

from datetime import date, datetime, timezone

ACTIONS = (
    ("watch", "Watch"),
    ("accumulate", "Accumulate"),
    ("hold", "Hold"),
    ("reduce", "Reduce"),
    ("avoid", "Avoid"),
)

TREND_LABELS = {"up": "Up", "down": "Down", "sideways": "Sideways"}


def num(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{float(value):,.{digits}f}"


def money(value, currency: str = "") -> str:
    if value is None:
        return "—"
    prefix = f"{currency} " if currency else ""
    return f"{prefix}{float(value):,.2f}"


def signed_ratio(value, digits: int = 1) -> str:
    if value is None:
        return "—"
    pct = float(value) * 100
    sign = "+" if pct > 0 else ""
    return f"{sign}{pct:.{digits}f}%"


def ratio_class(value) -> str:
    if value is None or abs(float(value)) < 1e-12:
        return "flat"
    return "up" if float(value) > 0 else "down"


def compact(value) -> str:
    if value is None:
        return "—"
    number = float(value)
    sign = "-" if number < 0 else ""
    magnitude = abs(number)
    for suffix, size in (("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if magnitude >= size:
            return f"{sign}{magnitude / size:.2f}{suffix}"
    return f"{sign}{magnitude:,.2f}"


def stamp_date(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        value = value.date()
    return value.strftime("%d %b %Y")


def stamp_dt(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        value = value.astimezone(timezone.utc)
        return value.strftime("%d %b %Y %H:%M UTC")
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    return str(value)


def form_number(value) -> str:
    if value is None:
        return ""
    number = float(value)
    digits = 4 if abs(number) >= 1 else 8
    text = f"{number:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if text in {"", "-0"} else text


def coverage_label(value) -> str:
    if value is None:
        return "—"
    return f"{float(value):.0%}"
