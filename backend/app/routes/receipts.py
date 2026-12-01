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
from ..models import Category, Receipt, ReceiptBatch, ReceiptExtraction, ReceiptLineItem, Transaction, User
from ..schemas import ReceiptBatchSummary, ReceiptCategoryUpdate, ReceiptOut
from ..services.document_service import combine_documents_to_pdf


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
    batch_id: str | None = Query(default=None, min_length=32, max_length=32),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required")
    batch = None
    if batch_id:
        batch = db.get(ReceiptBatch, batch_id)
        if batch is None or batch.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Receipt batch not found")

    saved_files: list[tuple[str, str, Path]] = []
    source_pdf_path: Path | None = None
    previous_source_path = Path(batch.source_pdf_path) if batch and batch.source_pdf_path else None
    try:
        for upload in files:
            original_name, stored_name = validate_and_save(upload)
            saved_files.append((original_name, stored_name, UPLOAD_DIR / stored_name))

        if batch is None:
            batch = ReceiptBatch(
                id=uuid.uuid4().hex,
                user_id=current_user.id,
                processing_status="uploaded",
                source_pdf_path="",
            )

        existing_receipts = (
            db.query(Receipt)
            .filter(Receipt.batch_id == batch.id, Receipt.user_id == current_user.id)
            .order_by(Receipt.batch_order)
            .all()
        )
        document_paths = [
            resolve_receipt_path(receipt.file_path)
            for receipt in existing_receipts
        ] + [stored_path for _, _, stored_path in saved_files]
        source_pdf = combine_documents_to_pdf(document_paths)
        batch_directory = UPLOAD_DIR / "batches"
        batch_directory.mkdir(parents=True, exist_ok=True)
        source_pdf_path = batch_directory / f"{batch.id}-{uuid.uuid4().hex}-source.pdf"
        source_pdf_path.write_bytes(source_pdf.getvalue())

        if batch not in db:
            db.add(batch)
        batch.source_pdf_path = str(source_pdf_path)
        batch.processing_status = "uploaded"
        batch.report_pdf_path = None
        batch.report_title = None
        new_receipts = [
            Receipt(
                user_id=current_user.id,
                original_filename=original_name,
                stored_filename=stored_name,
                file_path=str(stored_path),
                batch_id=batch.id,
                batch_order=len(existing_receipts) + index,
            )
            for index, (original_name, stored_name, stored_path) in enumerate(saved_files)
        ]
        db.add_all(new_receipts)
        db.commit()
        for receipt in new_receipts:
            db.refresh(receipt)
    except ValueError as exc:
        db.rollback()
        for _, _, saved_path in saved_files:
            saved_path.unlink(missing_ok=True)
        if source_pdf_path is not None:
            source_pdf_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        for _, _, saved_path in saved_files:
            saved_path.unlink(missing_ok=True)
        if source_pdf_path is not None:
            source_pdf_path.unlink(missing_ok=True)
        raise

    if previous_source_path and previous_source_path != source_pdf_path:
        previous_source_path.unlink(missing_ok=True)
    return new_receipts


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


@router.get("/batches", response_model=list[ReceiptBatchSummary])
def list_receipt_batches(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(ReceiptBatch, func.count(Receipt.id))
        .outerjoin(Receipt, Receipt.batch_id == ReceiptBatch.id)
        .filter(ReceiptBatch.user_id == current_user.id)
        .group_by(ReceiptBatch.id)
        .order_by(ReceiptBatch.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        ReceiptBatchSummary(
            batch_id=batch.id,
            processing_status=batch.processing_status,
            created_at=batch.created_at,
            receipt_count=count,
            report_available=bool(
                batch.report_pdf_path and Path(batch.report_pdf_path).is_file()
            ),
        )
        for batch, count in rows
    ]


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
    if receipt.batch is not None:
        receipt.batch.report_pdf_path = None
        receipt.batch.report_title = None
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
    batch = receipt.batch
    old_source_path = Path(batch.source_pdf_path) if batch and batch.source_pdf_path else None
    replacement_source_path = None
    if batch is not None:
        remaining = (
            db.query(Receipt)
            .filter(
                Receipt.batch_id == batch.id,
                Receipt.user_id == current_user.id,
                Receipt.id != receipt.id,
            )
            .order_by(Receipt.batch_order)
            .all()
        )
        try:
            if remaining:
                if old_source_path is None:
                    raise HTTPException(status_code=409, detail="The combined source PDF is unavailable")
                source_pdf = combine_documents_to_pdf([
                    resolve_receipt_path(item.file_path) for item in remaining
                ])
                replacement_source_path = old_source_path.with_name(
                    f"{batch.id}-{uuid.uuid4().hex}-source.pdf"
                )
                replacement_source_path.write_bytes(source_pdf.getvalue())
                batch.source_pdf_path = str(replacement_source_path)
                for position, item in enumerate(remaining):
                    item.batch_order = position
                batch.report_pdf_path = None
                batch.report_title = None
            else:
                db.delete(batch)
            db.delete(receipt)
            db.commit()
        except Exception:
            db.rollback()
            if replacement_source_path is not None:
                replacement_source_path.unlink(missing_ok=True)
            raise
    else:
        db.delete(receipt)
        db.commit()
    if path.is_file():
        path.unlink(missing_ok=True)
    if old_source_path and old_source_path != replacement_source_path:
        old_source_path.unlink(missing_ok=True)
