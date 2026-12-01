from datetime import datetime
from decimal import Decimal
import os
from pathlib import Path
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..models import Category, Receipt, ReceiptBatch, ReceiptExtraction, ReceiptLineItem, Transaction, User
from ..database import get_db
from ..schemas import ConsolidatedPdfRequest, ReceiptExcelRequest, ReceiptPdfRequest
from ..services.analytics_service import scoped_query
from ..services.export_service import (
    consolidated_receipt_pdf,
    excel_report,
    pdf_report,
    receipt_documents_excel,
    receipt_documents_pdf,
)


router = APIRouter(prefix="/exports", tags=["exports"])


def filtered_transactions(
    db: Session,
    user: User,
    date_from: datetime | None,
    date_to: datetime | None,
    payer_name: str | None,
    transaction_id: str | None,
    amount_min: Decimal | None,
    amount_max: Decimal | None,
    payment_method: str | None,
    category_id: int | None = None,
) -> list[Transaction]:
    query = scoped_query(db, user.id, date_from, date_to)
    if category_id is not None:
        query = query.join(Receipt, Transaction.receipt_id == Receipt.id).filter(
            Receipt.category_id == category_id,
            Receipt.user_id == user.id,
        )
    if payer_name:
        query = query.filter(Transaction.payer_name.ilike(f"%{payer_name}%"))
    if transaction_id:
        query = query.filter(Transaction.transaction_id.ilike(f"%{transaction_id}%"))
    if amount_min is not None:
        query = query.filter(Transaction.amount >= amount_min)
    if amount_max is not None:
        query = query.filter(Transaction.amount <= amount_max)
    if payment_method:
        query = query.filter(Transaction.payment_method.ilike(f"%{payment_method}%"))
    return query.order_by(Transaction.transaction_date.desc()).all()


@router.get("/excel")
def export_excel(
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    payer_name: str | None = None,
    transaction_id: str | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    payment_method: str | None = None,
    category_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    transactions = filtered_transactions(db, current_user, date_from, date_to, payer_name, transaction_id, amount_min, amount_max, payment_method, category_id)
    output = excel_report(transactions)
    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="transactions.xlsx"'})


@router.get("/pdf")
def export_pdf(
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    payer_name: str | None = None,
    transaction_id: str | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    payment_method: str | None = None,
    category_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    transactions = filtered_transactions(db, current_user, date_from, date_to, payer_name, transaction_id, amount_min, amount_max, payment_method, category_id)
    output = pdf_report(transactions, date_from, date_to)
    return StreamingResponse(output, media_type="application/pdf",
                             headers={"Content-Disposition": 'attachment; filename="payment-report.pdf"'})


def _load_receipt_documents(
    receipt_ids: list[int] | None,
    db: Session,
    current_user: User,
    category_id: int | None = None,
    uncategorized: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    month: int | None = None,
    year: int | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    merchant: str | None = None,
    product: str | None = None,
    status_filter: str | None = None,
) -> list[tuple[Receipt, ReceiptExtraction]]:
    query = db.query(Receipt).filter(Receipt.user_id == current_user.id)
    if receipt_ids:
        query = query.filter(Receipt.id.in_(receipt_ids))
    if category_id is not None:
        category = db.get(Category, category_id)
        if category is None or category.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Category not found")
        query = query.filter(Receipt.category_id == category_id)
    if uncategorized:
        query = query.filter(Receipt.category_id.is_(None))
    if status_filter:
        query = query.filter(Receipt.processing_status == status_filter)
    transaction_date_filters = []
    upload_date_filters = []
    if date_from is not None:
        transaction_date_filters.append(Transaction.transaction_date >= date_from)
        upload_date_filters.append(Receipt.upload_date >= date_from)
    if date_to is not None:
        transaction_date_filters.append(Transaction.transaction_date <= date_to)
        upload_date_filters.append(Receipt.upload_date <= date_to)
    if month is not None:
        transaction_date_filters.append(func.strftime("%m", Transaction.transaction_date) == f"{month:02d}")
        upload_date_filters.append(func.strftime("%m", Receipt.upload_date) == f"{month:02d}")
    if year is not None:
        transaction_date_filters.append(func.strftime("%Y", Transaction.transaction_date) == str(year))
        upload_date_filters.append(func.strftime("%Y", Receipt.upload_date) == str(year))
    if transaction_date_filters:
        transaction_match = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == current_user.id,
            *transaction_date_filters,
        ).exists()
        has_transaction = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == current_user.id,
        ).exists()
        query = query.filter(or_(transaction_match, and_(~has_transaction, *upload_date_filters)))
    if amount_min is not None or amount_max is not None:
        amount_query = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == current_user.id,
        )
        if amount_min is not None:
            amount_query = amount_query.filter(Transaction.amount >= amount_min)
        if amount_max is not None:
            amount_query = amount_query.filter(Transaction.amount <= amount_max)
        query = query.filter(amount_query.exists())
    if merchant:
        term = f"%{merchant.strip()}%"
        transaction_match = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == current_user.id,
            Transaction.payer_name.ilike(term),
        ).exists()
        extraction_match = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == current_user.id,
            ReceiptExtraction.fields_json.ilike(term),
        ).exists()
        query = query.filter(or_(transaction_match, extraction_match))
    if product:
        item_match = (
            db.query(ReceiptLineItem.id)
            .join(ReceiptExtraction, ReceiptLineItem.extraction_id == ReceiptExtraction.id)
            .filter(
                ReceiptExtraction.receipt_id == Receipt.id,
                ReceiptExtraction.user_id == current_user.id,
                ReceiptLineItem.description.ilike(f"%{product.strip()}%"),
            )
            .exists()
        )
        query = query.filter(item_match)
    receipts = query.order_by(Receipt.upload_date.desc()).limit(501).all()
    if receipt_ids and len(receipts) != len(receipt_ids):
        raise HTTPException(status_code=404, detail="One or more receipts were not found")
    if len(receipts) > 500:
        raise HTTPException(status_code=422, detail="Limit filtered exports to 500 receipts")
    if not receipts:
        raise HTTPException(status_code=404, detail="No receipts match the export filters")
    receipt_ids = [receipt.id for receipt in receipts]

    extractions = db.query(ReceiptExtraction).filter(
        ReceiptExtraction.user_id == current_user.id,
        ReceiptExtraction.receipt_id.in_(receipt_ids),
    ).all()
    extraction_by_receipt = {item.receipt_id: item for item in extractions}
    if len(extraction_by_receipt) != len(receipt_ids):
        raise HTTPException(status_code=409, detail="Run OCR and save extraction for every selected receipt before exporting")
    if any(extraction.status != "reviewed" for extraction in extraction_by_receipt.values()):
        raise HTTPException(status_code=409, detail="Review and save every receipt extraction before exporting")

    receipt_by_id = {receipt.id: receipt for receipt in receipts}
    return [
        (receipt_by_id[receipt_id], extraction_by_receipt[receipt_id])
        for receipt_id in receipt_ids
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
        payload.uncategorized,
        payload.date_from,
        payload.date_to,
        payload.month,
        payload.year,
        payload.amount_min,
        payload.amount_max,
        payload.merchant,
        payload.product,
        payload.status_filter,
    )
    try:
        output = receipt_documents_pdf(
            documents,
            payload.include_raw_text,
            payload.date_from,
            payload.date_to,
            payload.month,
            payload.year,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return StreamingResponse(
        output,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="receipt-extractions.pdf"'},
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
        payload.uncategorized,
        payload.date_from,
        payload.date_to,
        payload.month,
        payload.year,
        payload.amount_min,
        payload.amount_max,
        payload.merchant,
        payload.product,
        payload.status_filter,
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
    documents = [(receipt_by_id[receipt_id], extraction_by_receipt.get(receipt_id)) for receipt_id in receipt_ids]
    try:
        output = consolidated_receipt_pdf(
            documents,
            batch_title=payload.batch_title,
            include_raw_text=payload.include_raw_text,
            batch_id=batch.id if batch else None,
            source_pdf_path=source_pdf_path,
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
