from datetime import datetime
from decimal import Decimal
import json
import logging
import os
from pathlib import Path
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, joinedload

from ..auth import get_current_user
from ..models import Category, Receipt, ReceiptBatch, ReceiptExtraction, ReceiptLineItem, Transaction, User
from ..database import get_db
from ..schemas import ConsolidatedPdfRequest, ReceiptExcelRequest, ReceiptPdfRequest
from .receipts import filter_receipts_query, resolve_receipt_path
from ..services.export_service import (
    consolidated_category_report_pdf,
    consolidated_receipt_pdf,
    grouped_temple_pdf,
    receipt_documents_excel,
    receipt_documents_pdf,
)


router = APIRouter(prefix="/exports", tags=["exports"])
logger = logging.getLogger("receiptiq.exports")


def _load_receipt_documents(
    receipt_ids: list[int] | None,
    db: Session,
    current_user: User,
    category_id: int | None = None,
    entity_group_id: int | None = None,
    uncategorized: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    month: int | None = None,
    year: int | None = None,
    amount: Decimal | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    merchant: str | None = None,
    donor: str | None = None,
    receipt_number: str | None = None,
    payment_method: str | None = None,
    product: str | None = None,
    status_filter: str | None = None,
    require_reviewed: bool = True,
    require_extraction: bool = True,
) -> list[tuple[Receipt, ReceiptExtraction | None]]:
    query = filter_receipts_query(
        db=db,
        user=current_user,
        category_id=category_id,
        entity_group_id=entity_group_id,
        uncategorized=uncategorized,
        date_from=date_from,
        date_to=date_to,
        month=month,
        year=year,
        amount=amount,
        amount_min=amount_min,
        amount_max=amount_max,
        merchant=merchant,
        donor=donor,
        receipt_number=receipt_number,
        payment_method=payment_method,
        product=product,
        status_filter=status_filter,
    )
    if receipt_ids:
        query = query.filter(Receipt.id.in_(receipt_ids))
    receipts = (
        query.options(joinedload(Receipt.category), joinedload(Receipt.entity_group))
        .order_by(Receipt.upload_date.desc())
        .limit(5001)
        .all()
    )
    if receipt_ids and len(receipts) != len(receipt_ids):
        raise HTTPException(status_code=404, detail="One or more receipts were not found")
    if len(receipts) > 5000:
        raise HTTPException(status_code=422, detail="Limit filtered exports to 5000 receipts")
    if not receipts:
        raise HTTPException(status_code=404, detail="No receipts match the export filters")
    ordered_ids = (
        [rid for rid in receipt_ids if any(r.id == rid for r in receipts)]
        if receipt_ids
        else [receipt.id for receipt in receipts]
    )

    extractions = (
        db.query(ReceiptExtraction)
        .options(joinedload(ReceiptExtraction.items))
        .filter(
            ReceiptExtraction.user_id == current_user.id,
            ReceiptExtraction.receipt_id.in_(ordered_ids),
        )
        .all()
    )
    extraction_by_receipt = {item.receipt_id: item for item in extractions}
    if require_extraction and len(extraction_by_receipt) != len(ordered_ids):
        raise HTTPException(status_code=409, detail="Run OCR and save extraction for every selected receipt before exporting")
    if require_reviewed and any(extraction.status != "reviewed" for extraction in extraction_by_receipt.values()):
        raise HTTPException(status_code=409, detail="Review and save every receipt extraction before exporting")

    receipt_by_id = {receipt.id: receipt for receipt in receipts}
    return [
        (receipt_by_id[receipt_id], extraction_by_receipt.get(receipt_id))
        for receipt_id in ordered_ids
    ]


@router.post("/receipts/pdf")
def export_receipt_pdf(
    payload: ReceiptPdfRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    documents = _load_receipt_documents(
        payload.receipt_ids,
        db,
        current_user,
        payload.category_id,
        payload.entity_group_id,
        payload.uncategorized,
        payload.date_from,
        payload.date_to,
        payload.month,
        payload.year,
        payload.amount,
        payload.amount_min,
        payload.amount_max,
        payload.merchant,
        payload.donor,
        payload.receipt_number,
        payload.payment_method,
        payload.product,
        payload.status_filter,
        require_reviewed=False,
        require_extraction=False,
    )
    file_items = [
        (receipt.original_filename, resolve_receipt_path(receipt.file_path))
        for receipt, _ in documents
    ]
    try:
        output, warnings = consolidated_category_report_pdf(
            documents,
            file_items=None,
            include_raw_text=payload.include_raw_text,
            date_from=payload.date_from,
            date_to=payload.date_to,
            append_originals=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    headers = {"Content-Disposition": 'attachment; filename="consolidated-receipt-report.pdf"'}
    if warnings:
        headers["X-Export-Warnings"] = "; ".join(warnings)[:500]
    return StreamingResponse(
        output,
        media_type="application/pdf",
        headers=headers,
    )


@router.post("/receipts/excel")
def export_receipt_excel(
    payload: ReceiptExcelRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    documents = _load_receipt_documents(
        payload.receipt_ids,
        db,
        current_user,
        payload.category_id,
        payload.entity_group_id,
        payload.uncategorized,
        payload.date_from,
        payload.date_to,
        payload.month,
        payload.year,
        payload.amount,
        payload.amount_min,
        payload.amount_max,
        payload.merchant,
        payload.donor,
        payload.receipt_number,
        payload.payment_method,
        payload.product,
        payload.status_filter,
        require_reviewed=False,
        require_extraction=False,
    )
    output = receipt_documents_excel(
        documents,
        payload.include_raw_text,
        payload.date_from,
        payload.date_to,
        payload.month,
        payload.year,
    )
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="receipt-extractions.xlsx"'},
    )


@router.post("/receipts/temple-pdf")
def export_grouped_temple_pdf(
    payload: ReceiptPdfRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    documents = _load_receipt_documents(
        payload.receipt_ids,
        db,
        current_user,
        payload.category_id,
        payload.entity_group_id,
        payload.uncategorized,
        payload.date_from,
        payload.date_to,
        payload.month,
        payload.year,
        payload.amount,
        payload.amount_min,
        payload.amount_max,
        payload.merchant,
        payload.donor,
        payload.receipt_number,
        payload.payment_method,
        payload.product,
        payload.status_filter,
        require_reviewed=False,
    )
    try:
        output = grouped_temple_pdf(
            documents,
            date_from=payload.date_from,
            date_to=payload.date_to,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return StreamingResponse(
        output,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="temple-donation-report.pdf"'},
    )


@router.post("/receipts/consolidated-pdf")
def export_consolidated_pdf(
    payload: ConsolidatedPdfRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    batch = None
    source_pdf_path = None
    if payload.batch_id:
        batch = db.get(ReceiptBatch, payload.batch_id)
        if batch is None or batch.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Receipt batch not found")
        source_pdf_path = Path(batch.source_pdf_path)
        if not source_pdf_path.is_file():
            raise HTTPException(status_code=409, detail="The combined source PDF is unavailable")
        receipts = (
            db.query(Receipt)
            .filter(Receipt.user_id == current_user.id, Receipt.batch_id == batch.id)
            .order_by(Receipt.batch_order)
            .all()
        )
        if not receipts:
            raise HTTPException(status_code=404, detail="Receipt batch is empty")
        receipt_ids = [receipt.id for receipt in receipts]
    else:
        receipt_ids = payload.receipt_ids or []
        receipts = (
            db.query(Receipt)
            .filter(Receipt.user_id == current_user.id, Receipt.id.in_(receipt_ids))
            .all()
        )
        if len(receipts) != len(receipt_ids):
            raise HTTPException(status_code=404, detail="One or more receipts were not found")

    receipt_by_id = {receipt.id: receipt for receipt in receipts}
    extractions = db.query(ReceiptExtraction).filter(
        ReceiptExtraction.user_id == current_user.id,
        ReceiptExtraction.receipt_id.in_(receipt_ids),
    ).all()
    extraction_by_receipt = {item.receipt_id: item for item in extractions}
    extracted_field_total = 0
    for ext in extractions:
        try:
            parsed_fields = json.loads(ext.fields_json or "[]")
            extracted_field_total += sum(
                1 for f in parsed_fields if f.get("value") is not None and str(f["value"]).strip()
            )
        except (TypeError, ValueError):
            pass
    logger.info(
        "Consolidated PDF export: batch_id=%s receipts=%d extractions=%d extracted_fields=%d",
        batch.id if batch else None,
        len(receipts),
        len(extractions),
        extracted_field_total,
    )
    if batch is not None and extracted_field_total == 0:
        raise HTTPException(
            status_code=422,
            detail="No usable extracted receipt data is available for this batch. Please re-run OCR or review failed receipts.",
        )
    try:
        if batch is not None:
            documents = [
                (
                    receipt,
                    extraction_by_receipt.get(receipt.id)
                    if receipt.processing_status == "processed"
                    else None,
                )
                for receipt in receipts
            ]
            file_items = [
                (receipt.original_filename, resolve_receipt_path(receipt.file_path))
                for receipt in receipts
            ]
            output, _warnings = consolidated_category_report_pdf(
                documents,
                file_items=None,
                include_raw_text=payload.include_raw_text,
                append_originals=False,
                report_title=payload.batch_title,
                batch_id=batch.id,
            )
        else:
            documents = [
                (receipt_by_id[receipt_id], extraction_by_receipt.get(receipt_id))
                for receipt_id in receipt_ids
            ]
            output = consolidated_receipt_pdf(
                documents,
                batch_title=payload.batch_title,
                include_raw_text=payload.include_raw_text,
            )
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if batch is not None:
        report_path = source_pdf_path.with_name(f"{batch.id}-report.pdf")
        temporary_path = report_path.with_name(f"{report_path.stem}-{uuid.uuid4().hex}.tmp")
        try:
            temporary_path.write_bytes(output.getvalue())
            os.replace(temporary_path, report_path)
        except OSError as exc:
            temporary_path.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail="Unable to store the consolidated PDF") from exc
        batch.report_pdf_path = str(report_path)
        batch.report_title = (payload.batch_title or "").strip() or "Consolidated Receipt Report"
        db.commit()
    return StreamingResponse(
        output,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="batch-receipt-report.pdf"'},
    )
