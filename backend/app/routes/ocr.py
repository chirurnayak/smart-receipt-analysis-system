import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import (
    ExtractionTemplate,
    Receipt,
    ReceiptBatch,
    ReceiptExtraction,
    ReceiptLineItem,
    Transaction,
    User,
)
from ..schemas import (
    ExtractionFieldDefinition,
    ExtractionTemplateCreate,
    ExtractionTemplateOut,
    ExtractionTemplateUpdate,
    OcrBatchResult,
    OcrField,
    OcrResult,
    ReceiptBatchItemOut,
    ReceiptBatchOut,
    ReceiptLineItemData,
    SaveReceiptExtraction,
)
from ..services.extraction_service import (
    DEFAULT_FIELDS,
    extract_configured_fields,
    extract_line_items,
    legacy_field_map,
    organize_extraction_sections,
    parse_date,
)
from ..services.gemini_service import GeminiProcessingError, extract_with_gemini, infer_section
from ..services.ocr_service import (
    OCRProcessingError,
    extract_document_text,
    extract_local_fallback,
)
from ..services.transaction_service import update_duplicate_status
from .receipts import resolve_receipt_path


router = APIRouter(prefix="/ocr", tags=["OCR"])


def _template_fields(template: ExtractionTemplate) -> list[dict]:
    return json.loads(template.fields_json)


def _template_out(template: ExtractionTemplate) -> ExtractionTemplateOut:
    return ExtractionTemplateOut(
        id=template.id,
        name=template.name,
        document_type=template.document_type,
        fields=[ExtractionFieldDefinition.model_validate(field) for field in _template_fields(template)],
        created_at=template.created_at,
        updated_at=template.updated_at,
    )


def _owned_template(template_id: int, db: Session, user: User) -> ExtractionTemplate:
    template = db.get(ExtractionTemplate, template_id)
    if not template or template.user_id != user.id:
        raise HTTPException(status_code=404, detail="Extraction template not found")
    return template


def _default_template(db: Session, user: User) -> ExtractionTemplate:
    template = (
        db.query(ExtractionTemplate)
        .filter(ExtractionTemplate.user_id == user.id)
        .order_by(ExtractionTemplate.id)
        .first()
    )
    if template:
        return template
    template = ExtractionTemplate(
        user_id=user.id,
        name="Receipt",
        document_type="receipt",
        fields_json=json.dumps(DEFAULT_FIELDS),
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return template


def _owned_receipt(receipt_id: int, db: Session, user: User) -> Receipt:
    receipt = db.get(Receipt, receipt_id)
    if not receipt or receipt.user_id != user.id:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return receipt


def _owned_batch(batch_id: str, db: Session, user: User) -> ReceiptBatch:
    batch = db.get(ReceiptBatch, batch_id)
    if not batch or batch.user_id != user.id:
        raise HTTPException(status_code=404, detail="Receipt batch not found")
    return batch


def _local_extraction(path: Path, language: str, handwritten: bool):
    if handwritten:
        return extract_local_fallback(path, language, handwritten=True)
    return extract_document_text(path, "paddle", language)


def _line_item_data(item: ReceiptLineItem) -> ReceiptLineItemData:
    return ReceiptLineItemData(
        description=item.description,
        category=item.category,
        quantity=item.quantity,
        unit_price=item.unit_price,
        total=item.total,
        confidence=item.confidence,
    )


def _result(
    receipt_id: int,
    processing_status: str,
    raw_text: str,
    fields: list[dict],
    items: list[dict],
    engine: str | None,
    warnings: list[str],
    template_id: int | None,
    saved: bool,
    message: str | None = None,
) -> OcrResult:
    legacy_fields = legacy_field_map(fields)
    return OcrResult(
        receipt_id=receipt_id,
        processing_status=processing_status,
        extracted_text=raw_text,
        payer_name=OcrField(**legacy_fields["payer_name"]),
        transaction_id=OcrField(**legacy_fields["transaction_id"]),
        transaction_date=OcrField(**legacy_fields["transaction_date"]),
        amount=OcrField(**legacy_fields["amount"]),
        payment_method=OcrField(**legacy_fields["payment_method"]),
        reference_number=OcrField(**legacy_fields["reference_number"]),
        fields=fields,
        items=items,
        engine=engine,
        warnings=warnings,
        template_id=template_id,
        saved=saved,
        message=message,
    )


def _stored_result(receipt: Receipt, extraction: ReceiptExtraction) -> OcrResult:
    raw_fields = json.loads(extraction.fields_json)
    fields = [
        {
            **field,
            "section": field.get("section") or infer_section(field.get("key", ""), field.get("label", "")),
        }
        for field in raw_fields
    ]
    items = [
        _line_item_data(item).model_dump()
        for item in sorted(extraction.items, key=lambda row: row.position)
    ]
    return _result(
        receipt_id=receipt.id,
        processing_status=receipt.processing_status,
        raw_text=extraction.raw_text,
        fields=fields,
        items=items,
        engine=extraction.engine,
        warnings=json.loads(extraction.warnings_json),
        template_id=extraction.template_id,
        saved=extraction.status == "reviewed",
        message="Corrected extraction saved." if extraction.status == "reviewed" else "Review the extracted values.",
    )


@router.get("/templates", response_model=list[ExtractionTemplateOut])
def list_extraction_templates(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    templates = (
        db.query(ExtractionTemplate)
        .filter(ExtractionTemplate.user_id == current_user.id)
        .order_by(ExtractionTemplate.id)
        .all()
    )
    if not templates:
        templates = [_default_template(db, current_user)]
    return [_template_out(template) for template in templates]


@router.post(
    "/templates",
    response_model=ExtractionTemplateOut,
    status_code=status.HTTP_201_CREATED,
)
def create_extraction_template(
    payload: ExtractionTemplateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    name = payload.name.strip()
    if db.query(ExtractionTemplate).filter(
        ExtractionTemplate.user_id == current_user.id,
        ExtractionTemplate.name == name,
    ).first():
        raise HTTPException(status_code=409, detail="A template with this name already exists")
    template = ExtractionTemplate(
        user_id=current_user.id,
        name=name,
        document_type=payload.document_type.strip(),
        fields_json=json.dumps([field.model_dump() for field in payload.fields]),
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return _template_out(template)


@router.put("/templates/{template_id}", response_model=ExtractionTemplateOut)
def update_extraction_template(
    template_id: int,
    payload: ExtractionTemplateUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    template = _owned_template(template_id, db, current_user)
    changes = payload.model_dump(exclude_unset=True)
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        duplicate = db.query(ExtractionTemplate).filter(
            ExtractionTemplate.user_id == current_user.id,
            ExtractionTemplate.name == changes["name"],
            ExtractionTemplate.id != template.id,
        ).first()
        if duplicate:
            raise HTTPException(status_code=409, detail="A template with this name already exists")
    if "document_type" in changes:
        changes["document_type"] = changes["document_type"].strip()
    if "fields" in changes:
        fields = changes.pop("fields")
        if fields is None:
            raise HTTPException(status_code=422, detail="Template fields cannot be null")
        changes["fields_json"] = json.dumps(fields)
    for field, value in changes.items():
        setattr(template, field, value)
    db.commit()
    db.refresh(template)
    return _template_out(template)


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_extraction_template(
    template_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    template = _owned_template(template_id, db, current_user)
    db.delete(template)
    db.commit()


def _process_receipt(
    receipt: Receipt,
    template: ExtractionTemplate,
    db: Session,
    current_user: User,
    language: str,
) -> OcrResult:
    path = resolve_receipt_path(receipt.file_path)
    if not path.is_file():
        receipt.processing_status = "failed"
        db.commit()
        raise OCRProcessingError("Receipt file not found")

    definitions = _template_fields(template)
    warnings = []
    if current_user.gemini_ocr_enabled:
        try:
            gemini_result = extract_with_gemini(path, definitions, template.document_type)
            raw_text = gemini_result["raw_text"]
            result_engine = "gemini"
            fields = gemini_result["fields"]
            items = gemini_result["items"]
        except GeminiProcessingError as exc:
            fallback_messages = {
                "not_configured": "Gemini is not configured; local OCR was used.",
                "sdk_unavailable": "The Gemini SDK is unavailable; local OCR was used.",
                "rate_limited": "Gemini quota or rate limit was reached; local OCR was used.",
                "timeout": "Gemini timed out or exceeded its processing deadline; local OCR was used.",
                "authentication_failed": "Gemini authentication failed; local OCR was used.",
                "invalid_response": "Gemini returned an invalid response; local OCR was used.",
                "unsupported_document": "Gemini does not support this file type; local OCR was used.",
                "request_failed": "Gemini processing failed; local OCR was used.",
            }
            base_msg = fallback_messages.get(exc.category, "Gemini processing failed; local OCR was used.")
            detail = getattr(exc, "detail", None)
            warnings.append(f"{base_msg} ({detail})" if detail else base_msg)
            handwritten = any(
                term in template.document_type.casefold()
                for term in ("handwriting", "handwritten", "hand-written", "notes")
            )
            text_result = _local_extraction(path, language, handwritten)
            raw_text = text_result.raw_text
            result_engine = text_result.engine
            warnings.extend(text_result.warnings)
            items = extract_line_items(raw_text)
            fields = organize_extraction_sections(
                raw_text,
                extract_configured_fields(raw_text, definitions, line_items=items),
                items,
            )
    else:
        handwritten = any(
            term in template.document_type.casefold()
            for term in ("handwriting", "handwritten", "hand-written", "notes")
        )
        text_result = _local_extraction(path, language, handwritten)
        raw_text = text_result.raw_text
        result_engine = text_result.engine
        warnings.extend(text_result.warnings)
        items = extract_line_items(raw_text)
        fields = organize_extraction_sections(
            raw_text,
            extract_configured_fields(raw_text, definitions, line_items=items),
            items,
        )

    usable_raw_text = re.sub(r"(?m)^--- Page \d+ ---\s*$", "", raw_text)
    usable_raw_text = usable_raw_text.replace("[Page could not be rendered]", "").strip()
    has_usable_data = bool(
        usable_raw_text
        or items
        or any(field.get("value") and field["value"].strip() for field in fields)
    )
    if not has_usable_data:
        receipt.processing_status = "failed"
        db.commit()
        reason = "; ".join(warnings) if warnings else "No readable text could be extracted from this document."
        raise OCRProcessingError(reason)

    extraction = (
        db.query(ReceiptExtraction)
        .filter(
            ReceiptExtraction.receipt_id == receipt.id,
            ReceiptExtraction.user_id == current_user.id,
        )
        .first()
    )
    if extraction is None:
        extraction = ReceiptExtraction(receipt_id=receipt.id, user_id=current_user.id)
        db.add(extraction)
    extraction.template_id = template.id
    extraction.raw_text = raw_text
    extraction.engine = result_engine
    extraction.status = "needs_review"
    extraction.fields_json = json.dumps(fields, ensure_ascii=False)
    extraction.warnings_json = json.dumps(warnings, ensure_ascii=False)
    extraction.items.clear()
    for position, item in enumerate(items):
        extraction.items.append(ReceiptLineItem(position=position, **item))
    receipt.processing_status = "processed"
    if receipt.batch is not None:
        receipt.batch.report_pdf_path = None
        receipt.batch.report_title = None
    db.commit()
    db.refresh(extraction)
    return _stored_result(receipt, extraction).model_copy(
        update={"message": "Review and correct the extracted fields before saving."}
    )


@router.post("/{receipt_id}", response_model=OcrResult)
def scan_receipt(
    receipt_id: int,
    engine: Literal["gemini", "tesseract", "paddle", "trocr"] | None = Query(default=None),
    language: Literal["eng", "kan", "eng+kan"] = Query(default="eng+kan"),
    template_id: int | None = Query(default=None, gt=0),
    consent: bool | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    del engine, consent
    receipt = _owned_receipt(receipt_id, db, current_user)
    template = _owned_template(template_id, db, current_user) if template_id else _default_template(db, current_user)
    try:
        return _process_receipt(receipt, template, db, current_user, language)
    except (OCRProcessingError, OSError) as exc:
        receipt.processing_status = "failed"
        db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/batches/{batch_id}", response_model=ReceiptBatchOut)
def get_receipt_batch(
    batch_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    batch = _owned_batch(batch_id, db, current_user)
    receipts = (
        db.query(Receipt)
        .filter(Receipt.batch_id == batch.id, Receipt.user_id == current_user.id)
        .order_by(Receipt.batch_order)
        .all()
    )
    results = []
    for receipt in receipts:
        extraction = (
            db.query(ReceiptExtraction)
            .filter(
                ReceiptExtraction.receipt_id == receipt.id,
                ReceiptExtraction.user_id == current_user.id,
            )
            .first()
        )
        results.append(ReceiptBatchItemOut(
            receipt=receipt,
            extraction=_stored_result(receipt, extraction) if extraction else None,
        ))
    return ReceiptBatchOut(
        batch_id=batch.id,
        processing_status=batch.processing_status,
        created_at=batch.created_at,
        report_available=bool(
            batch.report_pdf_path and Path(batch.report_pdf_path).is_file()
        ),
        receipts=results,
    )


@router.post("/batches/{batch_id}", response_model=OcrBatchResult)
def scan_receipt_batch(
    batch_id: str,
    template_id: int | None = Query(default=None, gt=0),
    language: Literal["eng", "kan", "eng+kan"] = Query(default="eng+kan"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    batch = _owned_batch(batch_id, db, current_user)
    template = _owned_template(template_id, db, current_user) if template_id else _default_template(db, current_user)
    receipts = (
        db.query(Receipt)
        .filter(Receipt.batch_id == batch.id, Receipt.user_id == current_user.id)
        .order_by(Receipt.batch_order)
        .all()
    )
    if not receipts:
        raise HTTPException(status_code=404, detail="Receipt batch is empty")

    batch.processing_status = "processing"
    batch.report_pdf_path = None
    batch.report_title = None
    db.commit()

    results = []
    for receipt in receipts:
        try:
            results.append(_process_receipt(receipt, template, db, current_user, language))
        except (OCRProcessingError, OSError) as exc:
            receipt.processing_status = "failed"
            db.commit()
            results.append(_result(
                receipt_id=receipt.id,
                processing_status="failed",
                raw_text="",
                fields=[],
                items=[],
                engine=None,
                warnings=[str(exc)],
                template_id=template.id,
                saved=False,
                message="Extraction failed for this receipt.",
            ))

    successful_count = sum(result.processing_status == "processed" for result in results)
    batch.processing_status = (
        "completed" if successful_count == len(results)
        else "failed" if successful_count == 0
        else "partial"
    )
    db.commit()
    return OcrBatchResult(
        batch_id=batch.id,
        processing_status=batch.processing_status,
        results=results,
    )


@router.get("/{receipt_id}/extraction", response_model=OcrResult)
def get_receipt_extraction(
    receipt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    receipt = _owned_receipt(receipt_id, db, current_user)
    extraction = db.query(ReceiptExtraction).filter(
        ReceiptExtraction.receipt_id == receipt.id,
        ReceiptExtraction.user_id == current_user.id,
    ).first()
    if not extraction:
        raise HTTPException(status_code=404, detail="No OCR extraction is saved for this receipt")
    return _stored_result(receipt, extraction)


def _amount_value(fields: list[dict]) -> Decimal | None:
    for field in fields:
        if field["key"] not in {"total_amount", "amount"} or not field.get("value"):
            continue
        if field.get("confidence") not in {"high", "manual"}:
            return None
        amount_text = re.sub(r"[^\d,.-]", "", field["value"]).replace(",", "")
        try:
            amount = Decimal(amount_text)
        except InvalidOperation:
            return None
        return amount if amount > 0 else None
    return None


def _date_value(fields: list[dict]) -> datetime | None:
    for field in fields:
        if field["key"] not in {"date", "transaction_date"} or not field.get("value"):
            continue
        if field.get("confidence") not in {"high", "manual"}:
            return None
        return parse_date(field["value"])
    return None


def _sync_transaction(
    db: Session,
    user: User,
    receipt: Receipt,
    fields: list[dict],
) -> bool:
    amount = _amount_value(fields)
    transaction_date = _date_value(fields)
    if amount is None or transaction_date is None:
        return False

    values = {field["key"]: field.get("value") for field in fields}
    payer_name = values.get("payer_name") or values.get("merchant_name")
    transaction_id = values.get("transaction_id")
    payment_method = values.get("payment_method")
    reference_number = values.get("reference_number")
    transaction = (
        db.query(Transaction)
        .filter(Transaction.user_id == user.id, Transaction.receipt_id == receipt.id)
        .order_by(Transaction.id)
        .first()
    )
    if transaction is None:
        transaction = Transaction(
            user_id=user.id,
            receipt_id=receipt.id,
            amount=amount,
            transaction_date=transaction_date,
        )
        db.add(transaction)
    transaction.amount = amount
    transaction.transaction_date = transaction_date
    if payer_name:
        transaction.payer_name = payer_name
    if transaction_id:
        transaction.transaction_id = transaction_id
    if payment_method:
        transaction.payment_method = payment_method
    if reference_number:
        transaction.reference_number = reference_number
    db.flush()
    update_duplicate_status(db, user.id, transaction)
    return True


@router.put("/{receipt_id}/extraction", response_model=OcrResult)
def save_receipt_extraction(
    receipt_id: int,
    payload: SaveReceiptExtraction,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    receipt = _owned_receipt(receipt_id, db, current_user)
    extraction = db.query(ReceiptExtraction).filter(
        ReceiptExtraction.receipt_id == receipt.id,
        ReceiptExtraction.user_id == current_user.id,
    ).first()
    if not extraction:
        raise HTTPException(status_code=404, detail="Run OCR before saving corrected fields")

    selected_template_id = payload.template_id or extraction.template_id
    if selected_template_id:
        _owned_template(selected_template_id, db, current_user)
    field_values = []
    for field in payload.fields:
        value = field.value.strip() if field.value else None
        section = field.section or infer_section(field.key, field.label)
        field_values.append({
            **field.model_dump(),
            "section": section,
            "value": value,
            "confidence": "not_found" if value is None else field.confidence,
        })

    extraction.template_id = selected_template_id
    extraction.fields_json = json.dumps(field_values, ensure_ascii=False)
    extraction.status = "reviewed"
    extraction.items.clear()
    for position, item in enumerate(payload.items):
        extraction.items.append(
            ReceiptLineItem(position=position, **item.model_dump())
        )
    transaction_synced = _sync_transaction(db, current_user, receipt, field_values)
    receipt.processing_status = "processed"
    if receipt.batch is not None:
        receipt.batch.report_pdf_path = None
        receipt.batch.report_title = None
    db.commit()
    db.refresh(extraction)
    message = "Corrected values saved."
    if transaction_synced:
        message += " A transaction was created or updated for payment analytics."
    else:
        message += " No analytics transaction was created because a confirmed amount and date are required."
    return _stored_result(receipt, extraction).model_copy(update={"message": message})
