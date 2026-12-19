from __future__ import annotations

import html
import math

PALETTE = (
    "#1a4f78",
    "#2f6f9e",
    "#4f8fb8",
    "#7aa8c9",
    "#12324c",
    "#176392",
    "#6d8aa3",
    "#9bb4c7",
    "#3d6b78",
)
CHART_BG = "#ffffff"
CHART_INK = "#163047"
CHART_MUTED = "#5b6e80"
CHART_LINE = "#d5e1ec"
CHART_UP = "#176392"
CHART_DOWN = "#a3453c"
CHART_FONT = "Segoe UI, sans-serif"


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
        f'<rect width="{width}" height="{height}" fill="{CHART_BG}"/>',
    ]

    for step in range(4):
        tick = low + (high - low) * step / 3
        y = y_at(tick)
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" stroke="{CHART_LINE}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="{CHART_MUTED}" font-family="{CHART_FONT}">{_tick(tick)}</text>'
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
                f'<text x="{x:.1f}" y="{height - 10}" text-anchor="{anchor}" font-size="11" fill="{CHART_MUTED}" font-family="{CHART_FONT}">{label}</text>'
            )

    legend_x = left
    for item in series:
        color = item.get("color", "#243044")
        name = item.get("name", "")
        parts.append(f'<line x1="{legend_x}" y1="14" x2="{legend_x + 16}" y2="14" stroke="{color}" stroke-width="2"/>')
        parts.append(
            f'<text x="{legend_x + 20}" y="18" font-size="11" fill="{CHART_INK}" font-family="{CHART_FONT}">{name}</text>'
        )
        legend_x += 20 + 8 * max(len(name), 1) + 18

    parts.append("</svg>")
    return "".join(parts)


def donut_chart(slices: list[dict], width: int = 540, height: int = 300) -> str:
    usable = [item for item in slices if _ok(item.get("value")) and float(item["value"]) > 0]
    if not usable:
        return _empty(width, height, "No industry values to chart yet.")
    total = sum(float(item["value"]) for item in usable)
    cx, cy, outer, inner = 132, height / 2, 92, 54
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img">',
        "<title>Industry share of investment</title>",
        f'<rect width="{width}" height="{height}" fill="{CHART_BG}"/>',
    ]
    angle = -math.pi / 2
    for index, item in enumerate(usable):
        sweep = 2 * math.pi * float(item["value"]) / total
        color = item.get("color") or PALETTE[index % len(PALETTE)]
        parts.append(_donut_slice(cx, cy, outer, inner, angle, angle + sweep, color))
        angle += sweep
    parts.append(
        f'<text x="{cx}" y="{cy - 4}" text-anchor="middle" font-size="12" fill="{CHART_MUTED}" font-family="{CHART_FONT}">Industry</text>'
    )
    parts.append(
        f'<text x="{cx}" y="{cy + 14}" text-anchor="middle" font-size="13" fill="{CHART_INK}" font-family="{CHART_FONT}">{len(usable)} groups</text>'
    )
    legend_y = 36
    for index, item in enumerate(usable):
        color = item.get("color") or PALETTE[index % len(PALETTE)]
        label = _esc(_short(item.get("label") or "", 26))
        share = item.get("share") or ""
        parts.append(f'<rect x="268" y="{legend_y - 10}" width="11" height="11" rx="2" fill="{color}"/>')
        parts.append(
            f'<text x="286" y="{legend_y}" font-size="12" fill="{CHART_INK}" font-family="{CHART_FONT}">{label}</text>'
        )
        parts.append(
            f'<text x="{width - 14}" y="{legend_y}" text-anchor="end" font-size="12" fill="{CHART_MUTED}" font-family="{CHART_FONT}">{_esc(share)}</text>'
        )
        legend_y += 26
    parts.append("</svg>")
    return "".join(parts)


def hbar_chart(items: list[dict], title: str, width: int = 560, signed: bool = True) -> str:
    rows = [item for item in items if _ok(item.get("value"))]
    if not rows:
        return _empty(width, 220, "No growth figures to chart yet.")
    row_h = 28
    top, left, right, bottom = 18, 188, 62, 12
    height = top + bottom + row_h * len(rows)
    plot_w = width - left - right
    values = [float(item["value"]) for item in rows]
    span = max(abs(min(values)), abs(max(values)), 0.01)
    if not signed:
        span = max(max(values), 0.01)
        zero = left
    else:
        zero = left + plot_w / 2
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img">',
        f"<title>{_esc(title)}</title>",
        f'<rect width="{width}" height="{height}" fill="{CHART_BG}"/>',
    ]
    if signed:
        parts.append(
            f'<line x1="{zero:.1f}" y1="{top}" x2="{zero:.1f}" y2="{height - bottom}" stroke="{CHART_LINE}" stroke-width="1"/>'
        )
    for index, item in enumerate(rows):
        value = float(item["value"])
        y = top + index * row_h
        if signed:
            bar_w = (plot_w / 2) * (abs(value) / span)
            x = zero if value >= 0 else zero - bar_w
        else:
            bar_w = plot_w * (max(value, 0) / span)
            x = left
        color = CHART_UP if value >= 0 else CHART_DOWN
        label = _short(item.get("label") or "", 18)
        display = item.get("display") or ""
        parts.append(
            f'<text x="{left - 10}" y="{y + 16}" text-anchor="end" font-size="12" fill="{CHART_INK}" font-family="{CHART_FONT}">{_esc(label)}</text>'
        )
        parts.append(f'<rect x="{x:.1f}" y="{y + 6}" width="{max(bar_w, 1):.1f}" height="14" rx="3" fill="{color}"/>')
        parts.append(
            f'<text x="{width - 10}" y="{y + 16}" text-anchor="end" font-size="12" fill="{CHART_MUTED}" font-family="{CHART_FONT}">{_esc(display)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def column_chart(items: list[dict], title: str, width: int = 860, height: int = 300) -> str:
    rows = [item for item in items if _ok(item.get("value"))]
    if not rows:
        return _empty(width, height, "No holding growth to chart yet.")
    left, right, top, bottom = 48, 16, 28, 64
    plot_w = width - left - right
    plot_h = height - top - bottom
    values = [float(item["value"]) for item in rows]
    span = max(abs(min(values)), abs(max(values)), 0.01)
    zero = top + plot_h / 2
    gap = plot_w / len(rows)
    bar_w = max(8, gap * 0.62)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img">',
        f"<title>{_esc(title)}</title>",
        f'<rect width="{width}" height="{height}" fill="{CHART_BG}"/>',
        f'<text x="{left}" y="18" font-size="12" fill="{CHART_MUTED}" font-family="{CHART_FONT}">{_esc(title)}</text>',
        f'<line x1="{left}" y1="{zero:.1f}" x2="{width - right}" y2="{zero:.1f}" stroke="{CHART_LINE}" stroke-width="1"/>',
    ]
    for step, tick in ((0, span), (0.5, 0), (1, -span)):
        y = top + plot_h * step
        parts.append(
            f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="{CHART_MUTED}" font-family="{CHART_FONT}">{tick * 100:.0f}%</text>'
        )
    for index, item in enumerate(rows):
        value = float(item["value"])
        bar_h = (plot_h / 2) * (abs(value) / span)
        x = left + gap * index + (gap - bar_w) / 2
        y = zero - bar_h if value >= 0 else zero
        color = CHART_UP if value >= 0 else CHART_DOWN
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(bar_h, 1):.1f}" rx="3" fill="{color}"/>')
        label = _esc(item.get("label") or "")
        parts.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{height - 28}" text-anchor="end" transform="rotate(-40 {x + bar_w / 2:.1f} {height - 28})" font-size="10" fill="{CHART_INK}" font-family="{CHART_FONT}">{label}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _donut_slice(cx, cy, outer, inner, start, end, color) -> str:
    if end - start >= 2 * math.pi - 1e-6:
        end = start + 2 * math.pi - 1e-6
    large = 1 if end - start > math.pi else 0
    x1, y1 = _polar(cx, cy, outer, start)
    x2, y2 = _polar(cx, cy, outer, end)
    x3, y3 = _polar(cx, cy, inner, end)
    x4, y4 = _polar(cx, cy, inner, start)
    return (
        f'<path d="M {x1:.2f} {y1:.2f} A {outer} {outer} 0 {large} 1 {x2:.2f} {y2:.2f} '
        f'L {x3:.2f} {y3:.2f} A {inner} {inner} 0 {large} 0 {x4:.2f} {y4:.2f} Z" fill="{color}"/>'
    )


def _polar(cx, cy, radius, angle):
    return cx + radius * math.cos(angle), cy + radius * math.sin(angle)


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _short(value: str, limit: int) -> str:
    text = str(value)
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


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
        f'<rect width="{width}" height="{height}" fill="{CHART_BG}"/>'
        f'<text x="{width / 2}" y="{height / 2}" text-anchor="middle" fill="{CHART_MUTED}" font-size="14" font-family="{CHART_FONT}">{message}</text>'
        "</svg>"
    )
