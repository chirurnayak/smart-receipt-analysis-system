from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Any


DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d-%m-%y",
    "%d/%m/%y",
    "%d %B %Y",
    "%d %b %Y",
    "%Y-%m-%dT%H:%M:%S",
)

TEMPLE_DEFAULT_FIELDS = [
    {
        "key": "temple_name",
        "label": "Temple Name",
        "data_type": "text",
        "required": True,
        "display_order": 1,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Name of the temple or religious trust",
        "synonyms": ["temple", "devalaya", "trust", "sansthan"],
    },
    {
        "key": "temple_address",
        "label": "Temple Address",
        "data_type": "text",
        "required": False,
        "display_order": 2,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Location or address of the temple",
        "synonyms": ["address", "place", "city", "location"],
    },
    {
        "key": "receipt_number",
        "label": "Receipt Number",
        "data_type": "text",
        "required": False,
        "display_order": 3,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Donation receipt number",
        "synonyms": ["receipt no", "rec no", "sl no", "voucher no"],
    },
    {
        "key": "receipt_date",
        "label": "Receipt Date",
        "data_type": "date",
        "required": False,
        "display_order": 4,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Date of donation",
        "synonyms": ["date", "dt", "donation date"],
    },
    {
        "key": "donor_name",
        "label": "Donor Name",
        "data_type": "text",
        "required": False,
        "display_order": 5,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Name of the devotee or donor",
        "synonyms": ["donor", "devotee", "received from", "name", "payer"],
    },
    {
        "key": "amount_in_words",
        "label": "Amount in Words",
        "data_type": "text",
        "required": False,
        "display_order": 6,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Donation amount written in words",
        "synonyms": ["rupees", "in words", "sum of rupees"],
    },
    {
        "key": "amount_in_digits",
        "label": "Amount in Digits",
        "data_type": "currency",
        "required": True,
        "display_order": 7,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Numeric donation amount",
        "synonyms": ["amount", "total", "rs", "inr", "donation"],
    },
    {
        "key": "secretary_name",
        "label": "Secretary / Personnel Name",
        "data_type": "text",
        "required": False,
        "display_order": 8,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Authorized signatory or secretary name",
        "synonyms": ["secretary", "authorized signatory", "treasurer", "priest", "archaka"],
    },
    {
        "key": "payment_method",
        "label": "Payment Method",
        "data_type": "text",
        "required": False,
        "display_order": 9,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Cash, UPI, Cheque, Card, or Bank Transfer",
        "synonyms": ["mode", "paid by", "payment mode", "upi", "cash"],
    },
    {
        "key": "additional_notes",
        "label": "Additional Notes",
        "data_type": "text",
        "required": False,
        "display_order": 10,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Seva details, gotra, nakshatra, or extra remarks",
        "synonyms": ["seva", "purpose", "remarks", "notes", "gotra", "nakshatra"],
    },
]

GENERAL_DEFAULT_FIELDS = [
    {"key": "merchant_name", "label": "Merchant / Shop Name", "data_type": "text", "required": False, "display_order": 1, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["merchant", "shop", "store", "vendor"]},
    {"key": "receipt_number", "label": "Receipt / Invoice Number", "data_type": "text", "required": False, "display_order": 2, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["receipt no", "invoice no", "bill no"]},
    {"key": "date", "label": "Date", "data_type": "date", "required": False, "display_order": 3, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["date", "bill date"]},
    {"key": "payer_name", "label": "Customer / Payer Name", "data_type": "text", "required": False, "display_order": 4, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["customer", "payer", "name"]},
    {"key": "subtotal", "label": "Subtotal", "data_type": "currency", "required": False, "display_order": 5, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["sub total", "subtotal"]},
    {"key": "tax_gst", "label": "Tax / GST", "data_type": "currency", "required": False, "display_order": 6, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["gst", "tax", "cgst", "sgst"]},
    {"key": "discount", "label": "Discount", "data_type": "currency", "required": False, "display_order": 7, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["discount"]},
    {"key": "total_amount", "label": "Total Amount", "data_type": "currency", "required": True, "display_order": 8, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["total", "grand total", "net amount"]},
    {"key": "payment_method", "label": "Payment Method", "data_type": "text", "required": False, "display_order": 9, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["payment", "upi", "cash", "card"]},
    {"key": "additional_notes", "label": "Additional Notes", "data_type": "text", "required": False, "display_order": 10, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["notes", "remarks"]},
]

DONATION_DEFAULT_FIELDS = [
    {"key": "organization_name", "label": "Organization / Trust Name", "data_type": "text", "required": True, "display_order": 1, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["organization", "trust", "foundation", "charity"]},
    {"key": "receipt_number", "label": "Receipt Number", "data_type": "text", "required": False, "display_order": 2, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["receipt no", "donation no"]},
    {"key": "receipt_date", "label": "Date", "data_type": "date", "required": False, "display_order": 3, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["date"]},
    {"key": "donor_name", "label": "Donor Name", "data_type": "text", "required": False, "display_order": 4, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["donor", "received from", "name"]},
    {"key": "amount_in_words", "label": "Amount in Words", "data_type": "text", "required": False, "display_order": 5, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["rupees", "in words"]},
    {"key": "amount_in_digits", "label": "Amount", "data_type": "currency", "required": True, "display_order": 6, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["amount", "total", "rs"]},
    {"key": "payment_method", "label": "Payment Method", "data_type": "text", "required": False, "display_order": 7, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["payment", "mode"]},
    {"key": "additional_notes", "label": "Additional Notes", "data_type": "text", "required": False, "display_order": 8, "extract_by_ocr": True, "editable": True, "description": "", "synonyms": ["purpose", "notes", "80g"]},
]

CATEGORY_PRESETS: dict[str, list[dict[str, Any]]] = {
    "temple": TEMPLE_DEFAULT_FIELDS,
    "donation": DONATION_DEFAULT_FIELDS,
    "shopping": GENERAL_DEFAULT_FIELDS,
    "restaurant": GENERAL_DEFAULT_FIELDS,
    "medical": GENERAL_DEFAULT_FIELDS,
    "travel": GENERAL_DEFAULT_FIELDS,
    "other": GENERAL_DEFAULT_FIELDS,
}


def default_fields_for_category(name: str) -> list[dict[str, Any]]:
    normalized = name.strip().casefold()
    if "temple" in normalized:
        preset = TEMPLE_DEFAULT_FIELDS
    elif "donation" in normalized or "charity" in normalized:
        preset = DONATION_DEFAULT_FIELDS
    else:
        preset = CATEGORY_PRESETS.get(normalized, GENERAL_DEFAULT_FIELDS)
    return [dict(field, enabled=bool(field.get("enabled", True)), synonyms=list(field.get("synonyms", []))) for field in preset]


def normalize_category_fields(raw_fields: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if not raw_fields:
        return []
    normalized = []
    for idx, field in enumerate(raw_fields, start=1):
        normalized.append({
            "key": str(field["key"]).strip(),
            "label": str(field["label"]).strip(),
            "data_type": field.get("data_type", "text"),
            "enabled": bool(field.get("enabled", True)),
            "required": bool(field.get("required", False)),
            "display_order": int(field.get("display_order", idx)),
            "extract_by_ocr": bool(field.get("extract_by_ocr", True)),
            "editable": bool(field.get("editable", True)),
            "description": str(field.get("description") or "").strip(),
            "synonyms": [str(s).strip() for s in field.get("synonyms", []) if str(s).strip()],
        })
    normalized.sort(key=lambda item: (item["display_order"], item["label"].casefold()))
    for idx, item in enumerate(normalized, start=1):
        item["display_order"] = idx
    return normalized


def parse_category_fields_json(fields_json: str | None) -> list[dict[str, Any]]:
    if not fields_json:
        return []
    try:
        loaded = json.loads(fields_json)
    except json.JSONDecodeError:
        return []
    if not isinstance(loaded, list):
        return []
    return normalize_category_fields(loaded)


def _parse_numeric_amount(value: Any) -> Decimal | None:
    if value is None:
        return None
    text = re.sub(r"/-\s*$", "", str(value).strip())
    cleaned = re.sub(r"[^\d,.-]", "", text).replace(",", "").lstrip(".").rstrip(".-")
    if not cleaned or cleaned in {"-", ".", "-."}:
        return None
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    return amount.quantize(Decimal("0.01")) if amount >= 0 else None


def _parse_date_value(value: Any) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    match = re.search(r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", text)
    if match:
        candidate = match.group(1)
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt)
            except ValueError:
                continue
    return None


def _first_field_value(fields: list[dict[str, Any]], *keys: str) -> str | None:
    key_set = {k.casefold() for k in keys}
    for field in fields:
        if str(field.get("key") or "").casefold() in key_set:
            val = field.get("value")
            if val is not None and str(val).strip():
                return str(val).strip()
    return None


def sync_extraction_summary_columns(extraction: Any, fields: list[dict[str, Any]]) -> None:
    amount_val = _first_field_value(fields, "amount_in_digits", "total_amount", "grand_total", "amount")
    extraction.extracted_amount = _parse_numeric_amount(amount_val)

    date_val = _first_field_value(fields, "receipt_date", "date", "transaction_date")
    extraction.extracted_date = _parse_date_value(date_val)

    merchant_val = _first_field_value(fields, "temple_name", "organization_name", "merchant_name", "shop_name")
    extraction.extracted_merchant = merchant_val[:255] if merchant_val else None

    donor_val = _first_field_value(fields, "donor_name", "payer_name", "customer_name")
    extraction.extracted_donor = donor_val[:255] if donor_val else None

    receipt_no_val = _first_field_value(fields, "receipt_number", "invoice_number", "receipt_code", "transaction_id")
    extraction.extracted_receipt_number = receipt_no_val[:120] if receipt_no_val else None

    payment_val = _first_field_value(fields, "payment_method")
    extraction.extracted_payment_method = payment_val[:100] if payment_val else None
