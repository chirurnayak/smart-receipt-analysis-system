import json
from datetime import datetime
from decimal import Decimal
import mimetypes
import os
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import and_, extract, func, or_
from sqlalchemy.orm import Session, joinedload

from ..auth import get_current_user
from ..database import BACKEND_DIR, get_db
from ..models import (
    Category,
    EntityGroup,
    Receipt,
    ReceiptBatch,
    ReceiptExtraction,
    ReceiptLineItem,
    Transaction,
    User,
    indian_financial_year_label,
)
from ..schemas import (
    CategoryHierarchyNode,
    EntityGroupHierarchyNode,
    FinancialYearHierarchyNode,
    ReceiptBatchSummary,
    ReceiptCategoryUpdate,
    ReceiptEntityUpdate,
    ReceiptFilterSummary,
    ReceiptHierarchyOut,
    ReceiptOut,
)
from ..services.category_fields import sync_extraction_summary_columns
from ..services.document_service import combine_documents_to_pdf
from ..services.entity_service import assign_receipt_entity_group, update_receipt_entity_name
from ..services.storage_service import delete_stored_file, materialize_stored_file, upload_receipt_bytes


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
    if file_path.startswith("supabase://"):
        return materialize_stored_file(file_path)
    path = Path(file_path)
    if path.is_file():
        return path
    if not path.is_absolute():
        anchored = (BACKEND_DIR / path).resolve()
        if anchored.is_file():
            return anchored
    return path


def validate_and_save(upload: UploadFile, user_id: int | None = None) -> tuple[str, str, str]:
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
    object_key = f"user_{user_id}/{stored_name}" if user_id is not None else stored_name
    stored_path = upload_receipt_bytes(
        object_key=object_key,
        content=content,
        content_type=content_type,
        local_dir=UPLOAD_DIR,
        local_filename=stored_name,
    )
    return original_name, stored_name, stored_path


def _validate_category_id(db: Session, user: User, category_id: int | None) -> int | None:
    if category_id is None:
        return None
    category = db.get(Category, category_id)
    if category is None or category.user_id != user.id:
        raise HTTPException(status_code=404, detail="Category not found")
    return category.id


@router.post("", response_model=ReceiptOut, status_code=status.HTTP_201_CREATED)
def upload_receipt(
    file: UploadFile = File(...),
    category_id: int | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    validated_category_id = _validate_category_id(db, current_user, category_id)
    original_name, stored_name, stored_path = validate_and_save(file, current_user.id)
    receipt = Receipt(
        user_id=current_user.id,
        original_filename=original_name,
        stored_filename=stored_name,
        file_path=stored_path,
        category_id=validated_category_id,
    )
    db.add(receipt)
    db.commit()
    db.refresh(receipt)
    return receipt


@router.post("/bulk", response_model=list[ReceiptOut], status_code=status.HTTP_201_CREATED)
def upload_receipts(
    files: list[UploadFile] = File(...),
    batch_id: str | None = Query(default=None, min_length=32, max_length=32),
    category_id: int | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required")
    validated_category_id = _validate_category_id(db, current_user, category_id)
    batch = None
    if batch_id:
        batch = db.get(ReceiptBatch, batch_id)
        if batch is None or batch.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Receipt batch not found")

    saved_files: list[tuple[str, str, str]] = []
    source_pdf_path: Path | None = None
    previous_source_path = Path(batch.source_pdf_path) if batch and batch.source_pdf_path else None
    try:
        for upload in files:
            original_name, stored_name, stored_path = validate_and_save(upload, current_user.id)
            saved_files.append((original_name, stored_name, stored_path))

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
        ] + [resolve_receipt_path(stored_path) for _, _, stored_path in saved_files]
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
                category_id=validated_category_id,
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
            delete_stored_file(saved_path)
        if source_pdf_path is not None:
            source_pdf_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        for _, _, saved_path in saved_files:
            delete_stored_file(saved_path)
        if source_pdf_path is not None:
            source_pdf_path.unlink(missing_ok=True)
        raise

    if previous_source_path and previous_source_path != source_pdf_path:
        previous_source_path.unlink(missing_ok=True)
    return new_receipts


def _backfill_extraction_summaries(db: Session, user_id: int) -> None:
    pending = (
        db.query(ReceiptExtraction)
        .filter(
            ReceiptExtraction.user_id == user_id,
            ReceiptExtraction.fields_json != "[]",
            ReceiptExtraction.extracted_amount.is_(None),
            ReceiptExtraction.extracted_merchant.is_(None),
            ReceiptExtraction.extracted_donor.is_(None),
        )
        .all()
    )
    if not pending:
        return
    for extraction in pending:
        try:
            fields = json.loads(extraction.fields_json or "[]")
        except json.JSONDecodeError:
            continue
        if isinstance(fields, list) and fields:
            sync_extraction_summary_columns(extraction, fields)
    db.flush()


def filter_receipts_query(
    db: Session,
    user: User,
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
    financial_year: str | None = None,
):
    _backfill_extraction_summaries(db, user.id)
    query = db.query(Receipt).filter(Receipt.user_id == user.id)
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must be before date_to")
    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        raise HTTPException(status_code=422, detail="amount_min must not exceed amount_max")
    if category_id is not None:
        if uncategorized:
            raise HTTPException(status_code=422, detail="Choose either a category or uncategorized receipts")
        category = db.get(Category, category_id)
        if category is None or category.user_id != user.id:
            raise HTTPException(status_code=404, detail="Category not found")
        query = query.filter(Receipt.category_id == category_id)
    elif uncategorized:
        query = query.filter(Receipt.category_id.is_(None))
    if entity_group_id is not None:
        entity_group = db.get(EntityGroup, entity_group_id)
        if entity_group is None or entity_group.user_id != user.id:
            raise HTTPException(status_code=404, detail="Entity group not found")
        query = query.filter(Receipt.entity_group_id == entity_group_id)
    if status_filter:
        query = query.filter(Receipt.processing_status == status_filter)
    if financial_year is not None and financial_year.strip():
        fy_raw = financial_year.strip()
        if fy_raw.casefold() in {"date unknown", "unknown"}:
            query = query.filter(Receipt.upload_date.is_(None))
        else:
            fy_match = re.match(r"^(?:fy\s*)?(\d{4})(?:\s*[-/]\s*\d{2,4})?$", fy_raw, re.IGNORECASE)
            if not fy_match:
                raise HTTPException(
                    status_code=422,
                    detail="Invalid financial_year format. Use 'FY YYYY/YY' or 'Date Unknown'.",
                )
            fy_start = int(fy_match.group(1))
            fy_start_dt = datetime(fy_start, 4, 1, 0, 0, 0)
            fy_end_dt = datetime(fy_start + 1, 3, 31, 23, 59, 59, 999999)
            query = query.filter(
                Receipt.upload_date >= fy_start_dt,
                Receipt.upload_date <= fy_end_dt,
            )
    if month is not None and not 1 <= month <= 12:
        raise HTTPException(status_code=422, detail="month must be between 1 and 12")
    if year is not None and not 2000 <= year <= 2100:
        raise HTTPException(status_code=422, detail="year must be between 2000 and 2100")

    extraction_date_filters = []
    transaction_date_filters = []
    upload_date_filters = []
    if date_from is not None:
        extraction_date_filters.append(ReceiptExtraction.extracted_date >= date_from)
        transaction_date_filters.append(Transaction.transaction_date >= date_from)
        upload_date_filters.append(Receipt.upload_date >= date_from)
    if date_to is not None:
        extraction_date_filters.append(ReceiptExtraction.extracted_date <= date_to)
        transaction_date_filters.append(Transaction.transaction_date <= date_to)
        upload_date_filters.append(Receipt.upload_date <= date_to)
    if month is not None:
        extraction_date_filters.append(extract("month", ReceiptExtraction.extracted_date) == month)
        transaction_date_filters.append(extract("month", Transaction.transaction_date) == month)
        upload_date_filters.append(extract("month", Receipt.upload_date) == month)
    if year is not None:
        extraction_date_filters.append(extract("year", ReceiptExtraction.extracted_date) == year)
        transaction_date_filters.append(extract("year", Transaction.transaction_date) == year)
        upload_date_filters.append(extract("year", Receipt.upload_date) == year)
    if extraction_date_filters:
        matching_extraction_date = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == user.id,
            ReceiptExtraction.extracted_date.is_not(None),
            *extraction_date_filters,
        ).exists()
        has_extraction_date = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == user.id,
            ReceiptExtraction.extracted_date.is_not(None),
        ).exists()
        matching_transaction = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == user.id,
            *transaction_date_filters,
        ).exists()
        has_transaction = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == user.id,
        ).exists()
        query = query.filter(
            or_(
                matching_extraction_date,
                and_(~has_extraction_date, matching_transaction),
                and_(~has_extraction_date, ~has_transaction, *upload_date_filters),
            )
        )

    if amount is not None or amount_min is not None or amount_max is not None:
        ext_amount_query = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == user.id,
            ReceiptExtraction.extracted_amount.is_not(None),
        )
        txn_amount_query = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == user.id,
        )
        has_ext_amount = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == user.id,
            ReceiptExtraction.extracted_amount.is_not(None),
        ).exists()
        if amount is not None:
            ext_amount_query = ext_amount_query.filter(ReceiptExtraction.extracted_amount == amount)
            txn_amount_query = txn_amount_query.filter(Transaction.amount == amount)
        if amount_min is not None:
            ext_amount_query = ext_amount_query.filter(ReceiptExtraction.extracted_amount >= amount_min)
            txn_amount_query = txn_amount_query.filter(Transaction.amount >= amount_min)
        if amount_max is not None:
            ext_amount_query = ext_amount_query.filter(ReceiptExtraction.extracted_amount <= amount_max)
            txn_amount_query = txn_amount_query.filter(Transaction.amount <= amount_max)
        query = query.filter(or_(ext_amount_query.exists(), and_(~has_ext_amount, txn_amount_query.exists())))

    if merchant:
        term = f"%{merchant.strip()}%"
        ext_match = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == user.id,
            or_(
                ReceiptExtraction.extracted_merchant.ilike(term),
                and_(
                    ReceiptExtraction.extracted_merchant.is_(None),
                    ReceiptExtraction.fields_json.ilike(term),
                ),
            ),
        ).exists()
        txn_match = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == user.id,
            Transaction.payer_name.ilike(term),
        ).exists()
        query = query.filter(or_(ext_match, txn_match))

    if donor:
        term = f"%{donor.strip()}%"
        ext_match = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == user.id,
            or_(
                ReceiptExtraction.extracted_donor.ilike(term),
                and_(
                    ReceiptExtraction.extracted_donor.is_(None),
                    ReceiptExtraction.fields_json.ilike(term),
                ),
            ),
        ).exists()
        txn_match = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == user.id,
            Transaction.payer_name.ilike(term),
        ).exists()
        query = query.filter(or_(ext_match, txn_match))

    if receipt_number:
        term = f"%{receipt_number.strip()}%"
        ext_match = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == user.id,
            or_(
                ReceiptExtraction.extracted_receipt_number.ilike(term),
                and_(
                    ReceiptExtraction.extracted_receipt_number.is_(None),
                    ReceiptExtraction.fields_json.ilike(term),
                ),
            ),
        ).exists()
        txn_match = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == user.id,
            or_(Transaction.transaction_id.ilike(term), Transaction.reference_number.ilike(term)),
        ).exists()
        query = query.filter(or_(ext_match, txn_match))

    if payment_method:
        term = f"%{payment_method.strip()}%"
        ext_match = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == user.id,
            or_(
                ReceiptExtraction.extracted_payment_method.ilike(term),
                and_(
                    ReceiptExtraction.extracted_payment_method.is_(None),
                    ReceiptExtraction.fields_json.ilike(term),
                ),
            ),
        ).exists()
        txn_match = db.query(Transaction.id).filter(
            Transaction.receipt_id == Receipt.id,
            Transaction.user_id == user.id,
            Transaction.payment_method.ilike(term),
        ).exists()
        query = query.filter(or_(ext_match, txn_match))

    if product:
        item_match = (
            db.query(ReceiptLineItem.id)
            .join(ReceiptExtraction, ReceiptLineItem.extraction_id == ReceiptExtraction.id)
            .filter(
                ReceiptExtraction.receipt_id == Receipt.id,
                ReceiptExtraction.user_id == user.id,
                ReceiptLineItem.description.ilike(f"%{product.strip()}%"),
            )
            .exists()
        )
        query = query.filter(item_match)
    return query


@router.get("", response_model=list[ReceiptOut])
def list_receipts(
    category_id: int | None = Query(default=None, gt=0),
    entity_group_id: int | None = Query(default=None, gt=0),
    uncategorized: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    month: int | None = None,
    year: int | None = None,
    amount: Decimal | None = Query(default=None, ge=0),
    amount_min: Decimal | None = Query(default=None, ge=0),
    amount_max: Decimal | None = Query(default=None, ge=0),
    merchant: str | None = None,
    donor: str | None = None,
    receipt_number: str | None = None,
    payment_method: str | None = None,
    product: str | None = None,
    status_filter: str | None = None,
    financial_year: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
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
        financial_year=financial_year,
    )
    return (
        query.options(
            joinedload(Receipt.category),
            joinedload(Receipt.entity_group),
            joinedload(Receipt.extraction),
        )
        .order_by(Receipt.upload_date.desc())
        .all()
    )


def _build_category_hierarchy_nodes(receipts: list[Receipt]) -> list[CategoryHierarchyNode]:
    cat_buckets: dict[int | None, dict] = {}
    for receipt in receipts:
        cid = receipt.category_id
        if cid not in cat_buckets:
            cat_buckets[cid] = {
                "category_id": cid,
                "category_name": receipt.category.name if receipt.category else "Uncategorized",
                "color": receipt.category.color if receipt.category else "#64748b",
                "entities": {},
                "receipt_count": 0,
            }
        cat_bucket = cat_buckets[cid]
        cat_bucket["receipt_count"] += 1

        eid = receipt.entity_group_id
        if eid not in cat_bucket["entities"]:
            if receipt.entity_group is not None:
                e_name = receipt.entity_group.name
                e_addr = receipt.entity_group.address
                e_missing = bool(receipt.entity_group.is_missing)
            else:
                e_name = "Pending OCR / Unassigned"
                e_addr = None
                e_missing = receipt.processing_status == "processed"
            cat_bucket["entities"][eid] = {
                "entity_group_id": eid,
                "entity_name": e_name,
                "address": e_addr,
                "is_missing": e_missing,
                "receipts": [],
            }
        cat_bucket["entities"][eid]["receipts"].append(receipt)

    category_nodes: list[CategoryHierarchyNode] = []
    for cid, cdata in sorted(
        cat_buckets.items(),
        key=lambda item: (item[0] is None, item[1]["category_name"].casefold()),
    ):
        entity_nodes = [
            EntityGroupHierarchyNode(
                entity_group_id=edata["entity_group_id"],
                entity_name=edata["entity_name"],
                address=edata["address"],
                is_missing=edata["is_missing"],
                receipt_count=len(edata["receipts"]),
                receipts=edata["receipts"],
            )
            for eid, edata in sorted(
                cdata["entities"].items(),
                key=lambda item: (item[1]["is_missing"], item[0] is None, item[1]["entity_name"].casefold()),
            )
        ]
        category_nodes.append(
            CategoryHierarchyNode(
                category_id=cdata["category_id"],
                category_name=cdata["category_name"],
                color=cdata["color"],
                receipt_count=cdata["receipt_count"],
                entities=entity_nodes,
            )
        )
    return category_nodes


def _fy_sort_key(label: str) -> tuple[int, int]:
    if label == "Date Unknown":
        return (1, 0)
    match = re.match(r"^FY\s*(\d{4})(?:/\d{2})?$", label)
    if match:
        return (0, -int(match.group(1)))
    return (2, 0)


@router.get("/hierarchy", response_model=ReceiptHierarchyOut)
def get_receipt_hierarchy(
    category_id: int | None = Query(default=None, gt=0),
    entity_group_id: int | None = Query(default=None, gt=0),
    uncategorized: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    month: int | None = None,
    year: int | None = None,
    amount: Decimal | None = Query(default=None, ge=0),
    amount_min: Decimal | None = Query(default=None, ge=0),
    amount_max: Decimal | None = Query(default=None, ge=0),
    merchant: str | None = None,
    donor: str | None = None,
    receipt_number: str | None = None,
    payment_method: str | None = None,
    product: str | None = None,
    status_filter: str | None = None,
    financial_year: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    receipts = (
        filter_receipts_query(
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
            financial_year=financial_year,
        )
        .options(
            joinedload(Receipt.category),
            joinedload(Receipt.entity_group),
            joinedload(Receipt.extraction),
        )
        .order_by(Receipt.upload_date.desc())
        .all()
    )

    category_nodes = _build_category_hierarchy_nodes(receipts)

    fy_buckets: dict[str, list[Receipt]] = {}
    for receipt in receipts:
        fy_label = receipt.financial_year or "Date Unknown"
        fy_buckets.setdefault(fy_label, []).append(receipt)

    current_fy = indian_financial_year_label(datetime.now()) or f"FY {datetime.now().year}"
    available_fys = sorted(set(fy_buckets.keys()) | {current_fy}, key=_fy_sort_key)
    fy_nodes = [
        FinancialYearHierarchyNode(
            financial_year=fy_label,
            receipt_count=len(fy_receipts),
            categories=_build_category_hierarchy_nodes(fy_receipts),
        )
        for fy_label, fy_receipts in sorted(fy_buckets.items(), key=lambda item: _fy_sort_key(item[0]))
    ]
    return ReceiptHierarchyOut(
        total_receipts=len(receipts),
        available_financial_years=available_fys,
        financial_years=fy_nodes,
        categories=category_nodes,
    )


@router.get("/filter-summary", response_model=ReceiptFilterSummary)
def get_receipt_filter_summary(
    category_id: int | None = Query(default=None, gt=0),
    uncategorized: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    month: int | None = None,
    year: int | None = None,
    amount: Decimal | None = Query(default=None, ge=0),
    amount_min: Decimal | None = Query(default=None, ge=0),
    amount_max: Decimal | None = Query(default=None, ge=0),
    merchant: str | None = None,
    donor: str | None = None,
    receipt_number: str | None = None,
    payment_method: str | None = None,
    product: str | None = None,
    status_filter: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    receipts = filter_receipts_query(
        db=db,
        user=current_user,
        category_id=category_id,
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
    ).all()
    if not receipts:
        return ReceiptFilterSummary(
            matching_receipts=0,
            total_amount=Decimal("0.00"),
            highest_amount=None,
            lowest_amount=None,
            unique_donors=0,
        )

    receipt_ids = [r.id for r in receipts]
    extractions = (
        db.query(ReceiptExtraction)
        .filter(
            ReceiptExtraction.user_id == current_user.id,
            ReceiptExtraction.receipt_id.in_(receipt_ids),
        )
        .all()
    )
    extraction_by_receipt = {e.receipt_id: e for e in extractions}

    transactions = (
        db.query(Transaction)
        .filter(
            Transaction.user_id == current_user.id,
            Transaction.receipt_id.in_(receipt_ids),
        )
        .order_by(Transaction.id)
        .all()
    )
    transaction_by_receipt: dict[int, Transaction] = {}
    for txn in transactions:
        if txn.receipt_id is not None and txn.receipt_id not in transaction_by_receipt:
            transaction_by_receipt[txn.receipt_id] = txn

    amounts: list[Decimal] = []
    donors: set[str] = set()
    for receipt in receipts:
        ext = extraction_by_receipt.get(receipt.id)
        txn = transaction_by_receipt.get(receipt.id)
        amt = ext.extracted_amount if ext and ext.extracted_amount is not None else (txn.amount if txn else None)
        if amt is not None:
            amounts.append(Decimal(amt))
        donor_name = (
            (ext.extracted_donor if ext and ext.extracted_donor else None)
            or (txn.payer_name if txn and txn.payer_name else None)
        )
        if donor_name and donor_name.strip():
            donors.add(" ".join(donor_name.casefold().split()))

    total_amount = sum(amounts, Decimal("0.00"))
    return ReceiptFilterSummary(
        matching_receipts=len(receipts),
        total_amount=total_amount,
        highest_amount=max(amounts) if amounts else None,
        lowest_amount=min(amounts) if amounts else None,
        unique_donors=len(donors),
    )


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
    db.flush()
    if receipt.extraction is not None:
        try:
            fields = json.loads(receipt.extraction.fields_json or "[]")
        except (TypeError, ValueError):
            fields = []
        assign_receipt_entity_group(db, current_user.id, receipt, fields)
    if receipt.batch is not None:
        receipt.batch.report_pdf_path = None
        receipt.batch.report_title = None
    db.commit()
    db.refresh(receipt)
    return receipt


@router.patch("/{receipt_id}/entity", response_model=ReceiptOut)
def update_receipt_entity(
    receipt_id: int,
    payload: ReceiptEntityUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    receipt = owned_receipt(receipt_id, db, current_user)
    update_receipt_entity_name(db, current_user.id, receipt, payload.entity_name)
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
    stored_file_ref = receipt.file_path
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
    delete_stored_file(stored_file_ref)
    if old_source_path and old_source_path != replacement_source_path:
        old_source_path.unlink(missing_ok=True)
