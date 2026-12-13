import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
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
from ..services.category_fields import (
    default_fields_for_category,
    parse_category_fields_json,
    sync_extraction_summary_columns,
)
from ..services.entity_service import assign_receipt_entity_group
from ..services.extraction_service import (
    DEFAULT_FIELDS,
    extract_configured_fields,
    extract_line_items,
    legacy_field_map,
    organize_extraction_sections,
    parse_date,
    reconcile_amount_fields,
)
from ..services.gemini_service import GeminiProcessingError, extract_with_gemini, infer_section
from ..services.ocr_service import (
    OCRProcessingError,
    OCRTextResult,
    extract_amount_box_value,
    extract_document_text,
    is_usable_ocr_text,
)

logger = logging.getLogger("receiptiq.ocr")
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


def _is_handwritten_document(document_type: str) -> bool:
    return any(
        term in document_type.casefold()
        for term in ("handwriting", "handwritten", "hand-written", "notes")
    )


def _primary_ocr_engine(language: str, handwritten: bool) -> str:
    del language, handwritten
    return "tesseract"


def _ocr_confidence_threshold(engine: str) -> float:
    del engine
    return 70.0


def _ocr_result_is_confident(result: OCRTextResult) -> bool:
    if not is_usable_ocr_text(result.raw_text):
        return False
    if result.confidence is None:
        return True
    return result.confidence >= _ocr_confidence_threshold(result.engine)


def _recognize_with_engine(
    path: Path,
    engine: str,
    language: str,
) -> tuple[OCRTextResult | None, str | None]:
    try:
        result = extract_document_text(
            path, engine, language, allow_fallback=False
        )
        return result, None
    except (OCRProcessingError, OSError) as exc:
        return None, f"{engine} OCR failed: {exc}"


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


def _category_extraction_config(receipt: Receipt) -> tuple[list[dict] | None, list[dict] | None, str | None]:
    if not receipt.category:
        return None, None, None
    all_fields = parse_category_fields_json(getattr(receipt.category, "fields_json", None))
    if not all_fields and getattr(receipt.category, "fields_json", "[]") == "[]":
        all_fields = default_fields_for_category(receipt.category.name)
    if not all_fields:
        return None, None, receipt.category.name
    ocr_fields = [
        {
            "key": field["key"],
            "label": field["label"],
            "data_type": field.get("data_type", "text"),
            "enabled": True,
            "description": field.get("description", ""),
            "synonyms": field.get("synonyms", []),
        }
        for field in all_fields
        if field.get("extract_by_ocr", True)
    ]
    return all_fields, ocr_fields, receipt.category.name


def _order_and_complete_category_fields(
    extracted_fields: list[dict],
    category_fields: list[dict],
) -> list[dict]:
    by_key = {field["key"]: field for field in extracted_fields}
    ordered: list[dict] = []
    seen_keys: set[str] = set()
    for cfg in category_fields:
        key = cfg["key"]
        seen_keys.add(key)
        if key in by_key:
            item = dict(by_key[key])
            item["label"] = cfg["label"]
            item["section"] = item.get("section") or infer_section(key, cfg["label"])
            ordered.append(item)
        else:
            ordered.append({
                "key": key,
                "label": cfg["label"],
                "section": infer_section(key, cfg["label"]),
                "value": None,
                "confidence": "not_found",
            })
    for field in extracted_fields:
        if field["key"] not in seen_keys:
            ordered.append(field)
    return ordered


def _extract_receipt_payload(
    path: Path,
    definitions: list[dict],
    document_type: str,
    language: str,
    gemini_enabled: bool,
    category_all_fields: list[dict] | None,
) -> tuple[str, str, list[dict], list[dict], list[str]]:
    if not path.is_file():
        raise OCRProcessingError("Receipt file not found")

    warnings: list[str] = []
    handwritten = _is_handwritten_document(document_type)
    primary_engine = _primary_ocr_engine(language, handwritten)
    raw_text = ""
    result_engine = primary_engine
    fields: list[dict] = []
    items: list[dict] = []
    gemini_used = False

    if gemini_enabled:
        try:
            gemini_result = extract_with_gemini(path, definitions, document_type)
            raw_text = gemini_result["raw_text"]
            result_engine = "gemini"
            fields = gemini_result["fields"]
            items = gemini_result["items"]
            gemini_used = True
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

    if not gemini_used:
        primary_result, primary_error = _recognize_with_engine(path, primary_engine, language)
        if primary_result is not None:
            warnings.extend(primary_result.warnings)
            raw_text = primary_result.raw_text
            result_engine = primary_result.engine
        else:
            if primary_error:
                warnings.append(primary_error)
        items = extract_line_items(raw_text)
        fields = organize_extraction_sections(
            raw_text,
            extract_configured_fields(raw_text, definitions, line_items=items),
            items,
        )

    if category_all_fields:
        fields = _order_and_complete_category_fields(fields, category_all_fields)

    # If numeric amount is still missing, attempt focused amount-box OCR on the image
    amount_field = next(
        (f for f in fields if f.get("key") in {"amount_in_digits", "total_amount", "amount"}),
        None,
    )
    if amount_field is not None and not amount_field.get("value"):
        box_amount = extract_amount_box_value(path)
        if box_amount:
            amount_field["value"] = box_amount
            amount_field["confidence"] = "review"
            warnings.append(f"Handwritten amount box read as ₹{box_amount} (marked for review).")

    reconcile_amount_fields(fields, warnings)

    non_empty_field_count = sum(
        1 for field in fields if field.get("value") is not None and str(field["value"]).strip()
    )
    has_usable_data = bool(non_empty_field_count > 0 or len(items) > 0)
    if not has_usable_data:
        reason = (
            "; ".join(warnings)
            if warnings
            else "No structured receipt fields could be extracted from this document."
        )
        raise OCRProcessingError(reason)

    logger.info(
        "OCR extraction finished: engine=%s non_empty_fields=%d items=%d",
        result_engine,
        non_empty_field_count,
        len(items),
    )
    return raw_text, result_engine, fields, items, warnings


def _save_receipt_payload(
    receipt: Receipt,
    template: ExtractionTemplate,
    db: Session,
    current_user: User,
    raw_text: str,
    result_engine: str,
    fields: list[dict],
    items: list[dict],
    warnings: list[str],
) -> OcrResult:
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
    sync_extraction_summary_columns(extraction, fields)
    entity_group = assign_receipt_entity_group(db, current_user.id, receipt, fields)
    if entity_group.is_missing and not any("Unknown Entity" in w for w in warnings):
        warnings.append("Entity name could not be identified; grouped under 'Unknown Entity' for manual review.")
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
    logger.info(
        "OCR extraction persisted: receipt_id=%s batch_id=%s engine=%s",
        receipt.id,
        receipt.batch_id,
        result_engine,
    )
    return _stored_result(receipt, extraction).model_copy(
        update={"message": "Review and correct the extracted fields before saving."}
    )


def _process_receipt(
    receipt: Receipt,
    template: ExtractionTemplate,
    db: Session,
    current_user: User,
    language: str,
    use_category_fields: bool = False,
) -> OcrResult:
    path = resolve_receipt_path(receipt.file_path)
    if not path.is_file():
        receipt.processing_status = "failed"
        db.commit()
        raise OCRProcessingError("Receipt file not found")

    category_all_fields, category_ocr_fields, category_doc_type = (
        _category_extraction_config(receipt) if use_category_fields else (None, None, None)
    )
    definitions = category_ocr_fields if category_ocr_fields is not None else _template_fields(template)
    document_type = category_doc_type or template.document_type
    try:
        raw_text, result_engine, fields, items, warnings = _extract_receipt_payload(
            path=path,
            definitions=definitions,
            document_type=document_type,
            language=language,
            gemini_enabled=bool(current_user.gemini_ocr_enabled),
            category_all_fields=category_all_fields,
        )
    except (OCRProcessingError, OSError):
        receipt.processing_status = "failed"
        db.commit()
        raise
    return _save_receipt_payload(
        receipt=receipt,
        template=template,
        db=db,
        current_user=current_user,
        raw_text=raw_text,
        result_engine=result_engine,
        fields=fields,
        items=items,
        warnings=warnings,
    )


@router.post("/{receipt_id}", response_model=OcrResult)
def scan_receipt(
    receipt_id: int,
    engine: Literal["gemini", "tesseract"] | None = Query(default=None),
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
        return _process_receipt(
            receipt,
            template,
            db,
            current_user,
            language,
            use_category_fields=(template_id is None and receipt.category_id is not None),
        )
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

    use_category_fields_default = template_id is None
    prepared_jobs = []
    for receipt in receipts:
        path = resolve_receipt_path(receipt.file_path)
        use_cat = use_category_fields_default and receipt.category_id is not None
        category_all_fields, category_ocr_fields, category_doc_type = (
            _category_extraction_config(receipt) if use_cat else (None, None, None)
        )
        definitions = category_ocr_fields if category_ocr_fields is not None else _template_fields(template)
        document_type = category_doc_type or template.document_type
        prepared_jobs.append((receipt, path, definitions, document_type, category_all_fields))

    gemini_enabled = bool(current_user.gemini_ocr_enabled)

    def _run_job(job):
        _receipt, path, definitions, document_type, category_all_fields = job
        return _extract_receipt_payload(
            path=path,
            definitions=definitions,
            document_type=document_type,
            language=language,
            gemini_enabled=gemini_enabled,
            category_all_fields=category_all_fields,
        )

    extracted_outcomes: list[tuple[tuple | None, Exception | None]] = []
    if len(prepared_jobs) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(prepared_jobs))) as executor:
            futures = [executor.submit(_run_job, job) for job in prepared_jobs]
            for future in futures:
                try:
                    extracted_outcomes.append((future.result(), None))
                except (OCRProcessingError, OSError) as exc:
                    extracted_outcomes.append((None, exc))
    else:
        for job in prepared_jobs:
            try:
                extracted_outcomes.append((_run_job(job), None))
            except (OCRProcessingError, OSError) as exc:
                extracted_outcomes.append((None, exc))

    results = []
    for (receipt, *_), (payload, err) in zip(prepared_jobs, extracted_outcomes):
        if err is not None or payload is None:
            receipt.processing_status = "failed"
            db.commit()
            results.append(_result(
                receipt_id=receipt.id,
                processing_status="failed",
                raw_text="",
                fields=[],
                items=[],
                engine=None,
                warnings=[str(err)] if err else ["Extraction failed for this receipt."],
                template_id=template.id,
                saved=False,
                message="Extraction failed for this receipt.",
            ))
        else:
            raw_text, result_engine, fields, items, warnings = payload
            results.append(_save_receipt_payload(
                receipt=receipt,
                template=template,
                db=db,
                current_user=current_user,
                raw_text=raw_text,
                result_engine=result_engine,
                fields=fields,
                items=items,
                warnings=warnings,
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
        if field["key"] not in {"amount_in_digits", "total_amount", "grand_total", "amount"} or not field.get("value"):
            continue
        if field.get("confidence") not in {"high", "manual"}:
            return None
        amount_text = re.sub(r"/-\s*$", "", field["value"].strip())
        amount_text = re.sub(r"[^\d,.-]", "", amount_text).replace(",", "").lstrip(".").rstrip(".-")
        try:
            amount = Decimal(amount_text)
        except InvalidOperation:
            return None
        return amount if amount > 0 else None
    return None


def _date_value(fields: list[dict]) -> datetime | None:
    for field in fields:
        if field["key"] not in {"receipt_date", "date", "transaction_date"} or not field.get("value"):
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
    payer_name = (
        values.get("donor_name")
        or values.get("payer_name")
        or values.get("temple_name")
        or values.get("organization_name")
        or values.get("merchant_name")
    )
    transaction_id = values.get("transaction_id") or values.get("receipt_number")
    payment_method = values.get("payment_method")
    reference_number = values.get("reference_number") or values.get("receipt_number")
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
    sync_extraction_summary_columns(extraction, field_values)
    assign_receipt_entity_group(db, current_user.id, receipt, field_values)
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
