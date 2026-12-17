from __future__ import annotations

import re

_LINES = (
    "Equity Capital",
    "Reserves",
    "Borrowings",
    "Other Liabilities",
    "Total Liabilities",
    "Fixed Assets",
    "CWIP",
    "Investments",
    "Other Assets",
    "Total Assets",
)


def read_balance_sheet(section: dict | None) -> dict | None:
    if not section or not section.get("rows"):
        return None
    headers = [str(header) for header in (section.get("headers") or [])]
    if not headers:
        return None
    by_label = {_key(row.get("label")): row for row in section["rows"] if row.get("label")}
    lines = []
    numbers = {}
    for label in _LINES:
        row = by_label.get(_key(label))
        if row is None:
            continue
        raw_values = [str(value) for value in (row.get("values") or [])]
        if len(raw_values) < len(headers):
            raw_values = raw_values + [""] * (len(headers) - len(raw_values))
        raw_values = raw_values[-len(headers):]
        parsed = [_crore(value) for value in raw_values]
        change = _change(parsed)
        numbers[label] = parsed
        lines.append(
            {
                "label": label,
                "values": raw_values,
                "change": _signed(change),
            }
        )
    if not lines:
        return None
    return {
        "headers": headers,
        "note": (
            "Last four published balance-sheet columns, in Rs. crore. "
            "These are year-ends plus a later interim when one has been published. "
            "They are not four consecutive quarters."
        ),
        "lines": lines,
        "summary": _summary(headers, numbers),
    }


def _summary(headers: list[str], numbers: dict[str, list[float | None]]) -> str:
    start = headers[0]
    end = headers[-1]
    sentences = [f"Compared from {start} to {end}."]
    reserves = _change(numbers.get("Reserves") or [])
    borrowings = _change(numbers.get("Borrowings") or [])
    assets = _change(numbers.get("Total Assets") or [])
    if reserves is not None:
        sentences.append(f"Reserves {_moved(reserves)}.")
    if borrowings is not None:
        sentences.append(f"Borrowings {_moved(borrowings)}.")
    if assets is not None:
        sentences.append(f"Total assets {_moved(assets)}.")
    equity = _latest(numbers.get("Equity Capital"))
    reserve_now = _latest(numbers.get("Reserves"))
    debt_now = _latest(numbers.get("Borrowings"))
    base = None if equity is None and reserve_now is None else (equity or 0) + (reserve_now or 0)
    if debt_now is not None and base:
        sentences.append(f"Latest borrowings are {debt_now / base:.2f} times equity capital plus reserves.")
    fixed = _latest(numbers.get("Fixed Assets"))
    total = _latest(numbers.get("Total Assets"))
    if fixed is not None and total:
        sentences.append(f"Fixed assets are {fixed / total:.0%} of total assets.")
    return " ".join(sentences)


def _moved(change: float) -> str:
    if abs(change) < 0.005:
        return "were about unchanged"
    direction = "rose" if change > 0 else "fell"
    return f"{direction} {abs(change):.0%}"


def _latest(values: list[float | None] | None) -> float | None:
    if not values:
        return None
    for value in reversed(values):
        if value is not None:
            return value
    return None


def _change(values: list[float | None]) -> float | None:
    present = [(index, value) for index, value in enumerate(values) if value is not None]
    if len(present) < 2:
        return None
    first = present[0][1]
    last = present[-1][1]
    if first == 0:
        return None
    return (last - first) / abs(first)


def _signed(change: float | None) -> str:
    if change is None:
        return "—"
    sign = "+" if change > 0 else ""
    return f"{sign}{change:.0%}"


def _crore(text: str) -> float | None:
    cleaned = text.replace(",", "").replace("₹", "").strip()
    if not cleaned or cleaned in {"-", "—"}:
        return None
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    if not match:
        return None
    number = float(match.group(0))
    return -abs(number) if negative else number


def _key(label: str | None) -> str:
    return re.sub(r"\s+", " ", str(label or "").replace("+", " ")).strip().lower()
