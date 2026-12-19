from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, UploadHistory, UploadSet, utcnow


def holding_kind(document: Document) -> str:
    extracted = document.extracted or {}
    kind = extracted.get("holding_kind")
    if kind in {"nse", "isin"}:
        return kind
    holdings = extracted.get("holdings") or []
    if holdings and holdings[0].get("kind") == "isin":
        return "isin"
    return "nse"


def active_documents(db: Session) -> list[Document]:
    active_ids = select(UploadSet.id).where(UploadSet.status == "active")
    return list(
        db.scalars(
            select(Document)
            .where((Document.set_id.in_(active_ids)) | (Document.set_id.is_(None)))
            .order_by(Document.uploaded_at.desc(), Document.id.desc())
        ).all()
    )


def purge_documents(db: Session, documents: list[Document]) -> int:
    if not documents:
        return 0
    now = utcnow()
    set_ids = {document.set_id for document in documents if document.set_id}
    for document in documents:
        db.add(
            UploadHistory(
                set_id=document.set_id,
                document_id=document.id,
                kind=holding_kind(document),
                original_name=document.original_name,
                stored_name=document.stored_name,
                content_type=document.content_type,
                byte_size=document.byte_size,
                parse_status=document.parse_status,
                parse_error=document.parse_error,
                extracted=document.extracted or {},
                uploaded_at=document.uploaded_at,
                purged_at=now,
            )
        )
        db.delete(document)
    db.flush()
    for set_id in set_ids:
        remaining = db.scalar(select(Document.id).where(Document.set_id == set_id).limit(1))
        upload_set = db.get(UploadSet, set_id)
        if upload_set is not None and remaining is None:
            upload_set.status = "purged"
            upload_set.purged_at = now
    db.commit()
    return len(documents)


def purge_active(db: Session) -> int:
    return purge_documents(db, active_documents(db))


def combine_matched(rows: list[dict]) -> list[dict]:
    combined: dict[str, dict] = {}
    order: list[str] = []
    for row in rows:
        symbol = row.get("symbol") or ""
        if not symbol or row.get("status") != "scanned":
            continue
        quantity = row.get("quantity")
        if symbol not in combined:
            item = dict(row)
            item["quantity"] = float(quantity) if quantity is not None else 0.0
            item["sources"] = 1
            combined[symbol] = item
            order.append(symbol)
            continue
        current = combined[symbol]
        if quantity is not None:
            current["quantity"] = float(current.get("quantity") or 0) + float(quantity)
        current["sources"] = int(current.get("sources") or 1) + 1
        live = current.get("live_price")
        if live is not None and current.get("quantity") is not None:
            current["market_value"] = float(live) * float(current["quantity"])
    return [combined[symbol] for symbol in order]
