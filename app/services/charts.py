from __future__ import annotations

import math


def price_chart(dates: list[str], series: list[dict], width: int = 860, height: int = 300) -> str:
    left, right, top, bottom = 58, 18, 28, 32
    plot_w = width - left - right
    plot_h = height - top - bottom
    values = [v for item in series for v in item.get("values", []) if _ok(v)]
    if len(values) < 2:
        return _empty(width, height, "Not enough prices for a chart yet.")

    low = min(values)
    high = max(values)
    if math.isclose(low, high):
        low -= 1
        high += 1
    pad = (high - low) * 0.08
    low -= pad
    high += pad

    def x_at(index: int, count: int) -> float:
        if count <= 1:
            return left
        return left + plot_w * index / (count - 1)

    def y_at(value: float) -> float:
        return top + (high - value) / (high - low) * plot_h

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img">',
        "<title>Close price with moving averages</title>",
        f'<rect width="{width}" height="{height}" fill="#f5f9fc"/>',
    ]

    for step in range(4):
        tick = low + (high - low) * step / 3
        y = y_at(tick)
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" stroke="#d3deea" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="#5c6d7e" font-family="Georgia, serif">{_tick(tick)}</text>'
        )

    count = max(len(item.get("values", [])) for item in series)
    for item in series:
        vals = list(item.get("values", []))
        color = item.get("color", "#243044")
        stroke = item.get("width", 1.6)
        segments = _segments(vals, count, x_at, y_at)
        for segment in segments:
            if len(segment) < 2:
                continue
            path = " ".join(("M" if i == 0 else "L") + f"{x:.1f} {y:.1f}" for i, (x, y) in enumerate(segment))
            parts.append(
                f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{stroke}" stroke-linejoin="round" stroke-linecap="round"/>'
            )

    if dates:
        labels = [(0, dates[0])]
        if len(dates) > 2:
            labels.append((len(dates) // 2, dates[len(dates) // 2]))
        labels.append((len(dates) - 1, dates[-1]))
        for index, label in labels:
            x = x_at(index, len(dates))
            anchor = "start" if index == 0 else "end" if index == len(dates) - 1 else "middle"
            parts.append(
                f'<text x="{x:.1f}" y="{height - 10}" text-anchor="{anchor}" font-size="11" fill="#5c6d7e" font-family="Georgia, serif">{label}</text>'
            )

    legend_x = left
    for item in series:
        color = item.get("color", "#243044")
        name = item.get("name", "")
        parts.append(f'<line x1="{legend_x}" y1="14" x2="{legend_x + 16}" y2="14" stroke="{color}" stroke-width="2"/>')
        parts.append(
            f'<text x="{legend_x + 20}" y="18" font-size="11" fill="#1c2c3d" font-family="Georgia, serif">{name}</text>'
        )
        legend_x += 20 + 8 * max(len(name), 1) + 18

    parts.append("</svg>")
    return "".join(parts)


def _segments(values, count, x_at, y_at):
    segments = []
    current = []
    for index in range(count):
        value = values[index] if index < len(values) else None
        if not _ok(value):
            if current:
                segments.append(current)
                current = []
            continue
        current.append((x_at(index, count), y_at(float(value))))
    if current:
        segments.append(current)
    return segments


def _ok(value) -> bool:
    if value is None:
        return False
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return not math.isnan(number) and not math.isinf(number)


def _tick(value: float) -> str:
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    if abs(value) >= 100:
        return f"{value:.1f}"
    return f"{value:.2f}"


def _empty(width: int, height: int, message: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img">'
        f'<title>{message}</title>'
        f'<rect width="{width}" height="{height}" fill="#f5f9fc"/>'
        f'<text x="{width / 2}" y="{height / 2}" text-anchor="middle" fill="#5c6d7e" font-size="14" font-family="Georgia, serif">{message}</text>'
        "</svg>"
    )
