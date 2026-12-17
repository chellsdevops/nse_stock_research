from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.present import compact, stamp_dt

TEMPLATES = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES))
templates.env.filters["stamp"] = stamp_dt
templates.env.filters["compact"] = compact
templates.env.filters["q"] = lambda value: quote(str(value), safe="")


def render(request: Request, name: str, context: dict | None = None, status_code: int = 200):
    payload = {"request": request, **(context or {})}
    try:
        return templates.TemplateResponse(
            request=request,
            name=name,
            context=payload,
            status_code=status_code,
        )
    except TypeError:
        return templates.TemplateResponse(name, payload, status_code=status_code)
