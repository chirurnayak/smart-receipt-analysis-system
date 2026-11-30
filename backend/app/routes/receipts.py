from datetime import datetime
from decimal import Decimal
import mimetypes
import os
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import BACKEND_DIR, get_db
from ..models import Category, Receipt, ReceiptExtraction, ReceiptLineItem, Transaction, User
from ..schemas import ReceiptCategoryUpdate, ReceiptOut


router = APIRouter(prefix="/receipts", tags=["receipts"])
MAX_FILE_SIZE = int(os.getenv("MAX_UPLOAD_SIZE_BYTES", str(10 * 1024 * 1024)))
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}
_configured_upload_dir = Path(os.getenv("UPLOAD_DIR", "uploads"))
UPLOAD_DIR = (
    _configured_upload_dir
    if _configured_upload_dir.is_absolute()
    else (BACKEND_DIR / _configured_upload_dir).resolve()
)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def resolve_receipt_path(file_path: str) -> Path:
    path = Path(file_path)
    if path.is_file():
        return path
    if not path.is_absolute():
        anchored = (BACKEND_DIR / path).resolve()
        if anchored.is_file():
            return anchored
    return path


def validate_and_save(upload: UploadFile) -> tuple[str, str]:
    original_name = Path(upload.filename or "receipt").name
    suffix = Path(original_name).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported file type")
    content_type = (upload.content_type or "").lower()
    if content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported content type")
    content = upload.file.read(MAX_FILE_SIZE + 1)
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File exceeds maximum upload size")

    stored_name = f"{uuid.uuid4().hex}{suffix}"
    file_path = UPLOAD_DIR / stored_name
    file_path.write_bytes(content)
    return original_name, stored_name


@router.post("", response_model=ReceiptOut, status_code=status.HTTP_201_CREATED)
def upload_receipt(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    original_name, stored_name = validate_and_save(file)
    receipt = Receipt(
        user_id=current_user.id,
        original_filename=original_name,
        stored_filename=stored_name,
        file_path=str(UPLOAD_DIR / stored_name),
    )
    db.add(receipt)
    db.commit()
    db.refresh(receipt)
    return receipt


@router.post("/bulk", response_model=list[ReceiptOut], status_code=status.HTTP_201_CREATED)
def upload_receipts(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required")
    receipts = []
    for upload in files:
        original_name, stored_name = validate_and_save(upload)
        receipt = Receipt(
            user_id=current_user.id,
            original_filename=original_name,
            stored_filename=stored_name,
            file_path=str(UPLOAD_DIR / stored_name),
        )
        db.add(receipt)
        receipts.append(receipt)
    db.commit()
    for receipt in receipts:
        db.refresh(receipt)
    return receipts


@router.get("", response_model=list[ReceiptOut])
def list_receipts(
    category_id: int | None = Query(default=None, gt=0),
    uncategorized: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    month: int | None = None,
    year: int | None = None,
    amount_min: Decimal | None = Query(default=None, ge=0),
    amount_max: Decimal | None = Query(default=None, ge=0),
    merchant: str | None = None,
    product: str | None = None,
    status_filter: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Receipt).filter(Receipt.user_id == current_user.id)
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must be before date_to")
    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        raise HTTPException(status_code=422, detail="amount_min must not exceed amount_max")
    if category_id is not None:
        if uncategorized:
            raise HTTPException(status_code=422, detail="Choose either a category or uncategorized receipts")
        query = query.filter(Receipt.category_id == category_id)
    elif uncategorized:
        query = query.filter(Receipt.category_id.is_(None))
    if status_filter:
        query = query.filter(Receipt.processing_status == status_filter)
    if month is not None and not 1 <= month <= 12:
        raise HTTPException(status_code=422, detail="month must be between 1 and 12")
    if year is not None and not 2000 <= year <= 2100:
        raise HTTPException(status_code=422, detail="year must be between 2000 and 2100")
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
        matching_transaction = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == current_user.id,
            *transaction_date_filters,
        ).exists()
        has_transaction = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == current_user.id,
        ).exists()
        query = query.filter(
            or_(matching_transaction, and_(~has_transaction, *upload_date_filters))
        )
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
    return query.order_by(Receipt.upload_date.desc()).all()


def owned_receipt(receipt_id: int, db: Session, user: User) -> Receipt:
    receipt = db.get(Receipt, receipt_id)
    if not receipt or receipt.user_id != user.id:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return receipt


@router.get("/{receipt_id}", response_model=ReceiptOut)
def receipt_details(receipt_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return owned_receipt(receipt_id, db, current_user)


@router.patch("/{receipt_id}/category", response_model=ReceiptOut)
def assign_receipt_category(
    receipt_id: int,
    payload: ReceiptCategoryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    receipt = owned_receipt(receipt_id, db, current_user)
    if payload.category_id is not None:
        category = db.get(Category, payload.category_id)
        if category is None or category.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Category not found")
    receipt.category_id = payload.category_id
    db.commit()
    db.refresh(receipt)
    return receipt


@router.get("/{receipt_id}/download")
def download_receipt(receipt_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    receipt = owned_receipt(receipt_id, db, current_user)
    path = resolve_receipt_path(receipt.file_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Receipt file not found")
    return FileResponse(path, filename=receipt.original_filename)


@router.get("/{receipt_id}/preview")
def preview_receipt(receipt_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    receipt = owned_receipt(receipt_id, db, current_user)
    path = resolve_receipt_path(receipt.file_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Receipt file not found")
    media_type = mimetypes.guess_type(receipt.original_filename)[0] or "application/octet-stream"
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{receipt.stored_filename}"'},
    )


@router.delete("/{receipt_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_receipt(receipt_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    receipt = owned_receipt(receipt_id, db, current_user)
    path = resolve_receipt_path(receipt.file_path)
    if path.is_file():
        path.unlink()
    db.delete(receipt)
    db.commit()
