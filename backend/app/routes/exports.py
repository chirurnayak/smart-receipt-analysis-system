from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..models import Receipt, ReceiptExtraction, Transaction, User
from ..database import get_db
from ..schemas import ReceiptExcelRequest, ReceiptPdfRequest
from ..services.analytics_service import scoped_query
from ..services.export_service import (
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
) -> list[Transaction]:
    query = scoped_query(db, user.id, date_from, date_to)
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
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    transactions = filtered_transactions(db, current_user, date_from, date_to, payer_name, transaction_id, amount_min, amount_max, payment_method)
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
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    transactions = filtered_transactions(db, current_user, date_from, date_to, payer_name, transaction_id, amount_min, amount_max, payment_method)
    output = pdf_report(transactions, date_from, date_to)
    return StreamingResponse(output, media_type="application/pdf",
                             headers={"Content-Disposition": 'attachment; filename="payment-report.pdf"'})


def _load_receipt_documents(
    receipt_ids: list[int],
    db: Session,
    current_user: User,
) -> list[tuple[Receipt, ReceiptExtraction]]:
    receipts = db.query(Receipt).filter(
        Receipt.user_id == current_user.id,
        Receipt.id.in_(receipt_ids),
    ).all()
    if len(receipts) != len(receipt_ids):
        raise HTTPException(status_code=404, detail="One or more receipts were not found")

    extractions = db.query(ReceiptExtraction).filter(
        ReceiptExtraction.user_id == current_user.id,
        ReceiptExtraction.receipt_id.in_(receipt_ids),
    ).all()
    extraction_by_receipt = {item.receipt_id: item for item in extractions}
    if len(extraction_by_receipt) != len(receipt_ids):
        raise HTTPException(status_code=409, detail="Run OCR and save extraction for every selected receipt before exporting")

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
    documents = _load_receipt_documents(payload.receipt_ids, db, current_user)
    try:
        output = receipt_documents_pdf(documents, payload.include_raw_text)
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
    documents = _load_receipt_documents(payload.receipt_ids, db, current_user)
    output = receipt_documents_excel(documents, payload.include_raw_text)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="receipt-extractions.xlsx"'},
    )
