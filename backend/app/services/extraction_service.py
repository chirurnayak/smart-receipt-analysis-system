import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from .gemini_service import infer_section


DEFAULT_FIELDS = [
    {"key": "product_name", "label": "Product / Item name", "data_type": "text", "enabled": True},
    {"key": "description", "label": "Description", "data_type": "text", "enabled": True},
    {"key": "category", "label": "Category", "data_type": "text", "enabled": True},
    {"key": "quantity", "label": "Quantity", "data_type": "number", "enabled": True},
    {"key": "unit_price", "label": "Unit price", "data_type": "currency", "enabled": True},
    {"key": "total_amount", "label": "Total amount", "data_type": "currency", "enabled": True},
    {"key": "cash_amount", "label": "Cash", "data_type": "currency", "enabled": True},
    {"key": "change_amount", "label": "Change", "data_type": "currency", "enabled": True},
    {"key": "date", "label": "Date", "data_type": "date", "enabled": True},
    {"key": "merchant_name", "label": "Merchant / Shop name", "data_type": "text", "enabled": True},
    {"key": "tax_gst", "label": "Tax / GST", "data_type": "currency", "enabled": True},
    {"key": "payment_method", "label": "Payment method", "data_type": "text", "enabled": True},
    {"key": "transaction_id", "label": "Transaction ID", "data_type": "text", "enabled": True},
    {"key": "reference_number", "label": "Reference number", "data_type": "text", "enabled": True},
    {"key": "payer_name", "label": "Payer / Customer name", "data_type": "text", "enabled": True},
]

FIELD_ALIASES = {
    "product_name": r"item\s*name|product\s*name",
    "description": r"description|item\s*description",
    "category": r"category|item\s*category",
    "quantity": r"quantity|qty",
    "unit_price": r"unit\s*price|price\s*per\s*unit",
    "total_amount": (
        r"grand\s*total|total\s*(?:amount|payable|due)|net\s*amount|amount\s*paid|amount|total|"
        r"\u0c92\u0c9f\u0ccd(?:\u0c9f|\u0cac)\u0cc1"
    ),
    "cash_amount": r"cash(?:\s*(?:tendered|received|paid))?",
    "change_amount": r"change(?:\s*(?:due|returned))?",
    "date": (
        r"transaction\s*date|invoice\s*date|receipt\s*date|date|"
        r"\u0ca6\u0cbf\u0ca8\u0cbe\u0c82\u0c95"
    ),
    "merchant_name": r"merchant(?:\s*name)?|shop(?:\s*name)?|store(?:\s*name)?|seller|vendor",
    "temple_name": r"temple(?:\s*name)?|devalaya|sansthan|trust(?:\s*name)?",
    "temple_address": r"temple\s*address|address|place|location",
    "organization_name": r"organization(?:\s*name)?|trust(?:\s*name)?|foundation",
    "receipt_number": r"receipt\s*(?:no\.?|number|#)|rcpt\s*(?:no\.?|#)|sl\.?\s*no\.?",
    "receipt_date": r"receipt\s*date|donation\s*date|date|dt\.?|\u0ca6\u0cbf\u0ca8\u0cbe\u0c82\u0c95",
    "donor_name": r"donor(?:\s*name)?|devotee(?:\s*name)?|received\s*from|payer(?:\s*name)?",
    "amount_in_words": r"amount\s*in\s*words|in\s*words|sum\s*of\s*rupees|rupees",
    "amount_in_digits": r"amount\s*in\s*digits|donation\s*amount|total\s*amount|amount|total|rs\.?|inr",
    "secretary_name": r"secretary(?:\s*name)?|authorized\s*signatory|treasurer|priest|archaka",
    "additional_notes": r"additional\s*notes|notes|remarks|seva|purpose|gotra|nakshatra",
    "subtotal": r"sub\s*total|subtotal",
    "discount": r"discount|disc\.?",
    "tax_gst": r"gst|tax|\u0ca4\u0cc6\u0cb0\u0cbf\u0c97\u0cc6",
    "payment_method": r"payment\s*method|paid\s*via|mode\s*of\s*payment|payment\s*type",
    "transaction_id": r"transaction\s*(?:id|no\.?|number)|txn\s*(?:id|no\.?|number)",
    "reference_number": r"reference\s*(?:no\.?|number|id)?|ref\s*(?:no\.?|number|id)?",
    "payer_name": r"payer|customer\s*name|buyer\s*name|name",
}

AMOUNT_PATTERN = re.compile(r"(?:₹|INR|Rs\.?)?\s*(\d[\d,]*(?:\.\d{1,2})?)", re.IGNORECASE)
NUMBER_TOKEN = re.compile(
    r"(?<![\w.])(?:₹|INR|Rs\.?)?\s*(?P<number>-?[0-9oO][0-9oO,.]*)(?![\w.])",
    re.IGNORECASE,
)
DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d-%m-%y",
    "%d/%m/%y",
    "%d %B %Y",
    "%d %b %Y",
)


def _column_role(value: str) -> str | None:
    normalized = re.sub(r"[^a-z0-9 ]", " ", value.casefold())
    normalized = normalized.replace("0", "o").replace("1", "i")
    if re.search(r"\b(desc|description|item(?:\s+name)?|product(?:\s+name)?)\b", normalized):
        return "description"
    if re.search(r"\b(qty|quantity)\b", normalized):
        return "quantity"
    if re.search(r"\b(total|amount)\b", normalized):
        return "total"
    if re.search(r"\b(unit\s*)?(price|rate|cost)\b", normalized):
        return "unit_price"
    return None


def _split_table_columns(line: str) -> list[str] | None:
    if "|" in line:
        return [cell.strip() for cell in line.split("|")]
    if "\t" in line:
        return [cell.strip() for cell in re.split(r"\t+", line)]
    if re.search(r"\s{2,}", line.strip()):
        return [cell.strip() for cell in re.split(r"\s{2,}", line.strip())]
    return None


def _table_header_roles(line: str) -> list[str] | None:
    columns = _split_table_columns(line)
    if columns is None:
        columns = re.findall(
            r"unit\s*price|description|descripti[o0]n|qty|quantity|price|pr[i1]ce|"
            r"item(?:\s+name)?|product(?:\s+name)?|amount|total",
            line,
            flags=re.IGNORECASE,
        )
    roles = [_column_role(column) for column in columns]
    if "description" not in roles or not any(
        role in {"quantity", "unit_price", "total"} for role in roles
    ):
        return None
    return [role for role in roles if role is not None]


def _is_table_header(line: str) -> bool:
    return _table_header_roles(line) is not None


def _decimal_from_text(value: str) -> Decimal | None:
    normalized = value.strip().replace("O", "0").replace("o", "0")
    if "," in normalized and "." not in normalized:
        decimal_part = normalized.rsplit(",", 1)[-1]
        normalized = normalized.replace(",", ".") if len(decimal_part) in (1, 2) else normalized.replace(",", "")
    else:
        normalized = normalized.replace(",", "")
    try:
        return Decimal(normalized)
    except InvalidOperation:
        return None


def _number_matches(value: str) -> list[tuple[re.Match[str], Decimal]]:
    matches = []
    for match in NUMBER_TOKEN.finditer(value):
        number = _decimal_from_text(match.group("number"))
        if number is not None:
            matches.append((match, number))
    return matches


def _decimal_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _unique_labeled_values(text: str, aliases: str) -> list[str]:
    matcher = re.compile(
        rf"^\s*(?:{aliases})(?:\s*[:=#|]\s*|\s*-\s*|\s+)(.*?)\s*$",
        re.IGNORECASE,
    )
    return [
        match.group(1).strip()
        for line in text.splitlines()
        if not _is_table_header(line) and (match := matcher.match(line))
        and match.group(1).strip(" :=#|-")
    ]


def _amount_from_label(value: str) -> str | None:
    matches = _number_matches(value)
    if not matches:
        match = AMOUNT_PATTERN.search(value)
        if not match:
            return None
        amount = _decimal_from_text(match.group(1))
    else:
        amount = matches[0][1]
    if amount is None:
        return None
    try:
        return f"{amount:.2f}"
    except InvalidOperation:
        return None


def _normalize_date(value: str) -> str | None:
    value = value.strip()
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        pass
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(value, date_format).date().isoformat()
        except ValueError:
            continue
    return None


def _field_value(text: str, definition: dict[str, Any]) -> dict[str, Any]:
    key = definition["key"]
    label = definition["label"]
    aliases = FIELD_ALIASES.get(key)
    label_alias = re.escape(label)
    extra_aliases = [re.escape(str(s).strip()) for s in definition.get("synonyms", []) if str(s).strip()]
    alias_parts = [part for part in (aliases, label_alias, *extra_aliases) if part]
    aliases = rf"(?:{'|'.join(alias_parts)})"
    values = _unique_labeled_values(text, aliases)

    if key in {"total_amount", "amount_in_digits"}:
        priority_aliases = (
            r"amount\s*in\s*digits",
            r"donation\s*amount",
            r"grand\s*total",
            r"total\s*(?:amount|payable|due)",
            r"net\s*amount",
            r"amount\s*paid",
            r"amount",
            r"total",
            r"\u0c92\u0c9f\u0ccd(?:\u0c9f|\u0cac)\u0cc1",
            label_alias,
        )
        for priority in priority_aliases:
            candidates = _unique_labeled_values(text, priority)
            if not candidates:
                continue
            parsed = [p for p in (_amount_from_label(candidate) for candidate in candidates) if p is not None]
            if len(parsed) == 1:
                return {"key": key, "label": label, "section": infer_section(key, label), "value": parsed[0], "confidence": "high"}
            if parsed:
                return {"key": key, "label": label, "section": infer_section(key, label), "value": None, "confidence": "review"}
        return {"key": key, "label": label, "section": infer_section(key, label), "value": None, "confidence": "not_found"}

    if key == "tax_gst":
        if len(values) == 1 and values[0]:
            value = _amount_from_label(values[0]) if definition.get("data_type") == "currency" else values[0]
            return {"key": key, "label": label, "section": infer_section(key, label), "value": value, "confidence": "high"}
        if values:
            return {"key": key, "label": label, "section": infer_section(key, label), "value": None, "confidence": "review"}

    if key in {"date", "receipt_date"}:
        parsed_dates = [_normalize_date(value) for value in values]
        if len(parsed_dates) == 1 and parsed_dates[0] is not None:
            return {"key": key, "label": label, "section": infer_section(key, label), "value": parsed_dates[0], "confidence": "high"}
        if values:
            return {"key": key, "label": label, "section": infer_section(key, label), "value": None, "confidence": "review"}

    if key == "payment_method" and not values:
        method_pattern = re.compile(
            r"^\s*(cash|credit\s*card|debit\s*card|card|upi|bank\s*transfer|net\s*banking)\s*$",
            re.IGNORECASE,
        )
        values = [match.group(1) for line in text.splitlines() if (match := method_pattern.match(line))]

    if len(values) == 1 and values[0]:
        value = _amount_from_label(values[0]) if definition.get("data_type") == "currency" else values[0]
        return {
            "key": key,
            "label": label,
            "section": infer_section(key, label),
            "value": value,
            "confidence": "high",
        }
    if len(values) > 1:
        return {
            "key": key,
            "label": label,
            "section": infer_section(key, label),
            "value": None,
            "confidence": "review",
        }
    return {
        "key": key,
        "label": label,
        "section": infer_section(key, label),
        "value": None,
        "confidence": "not_found",
    }


def extract_configured_fields(
    text: str,
    definitions: list[dict[str, Any]],
    line_items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    items = extract_line_items(text) if line_items is None else line_items
    fields = [
        _field_value(text, definition)
        for definition in definitions
        if definition.get("enabled", True)
    ]
    descriptions = [item["description"] for item in items if item.get("description")]
    for field in fields:
        if field["value"] is not None:
            continue
        if field["key"] in {"product_name", "description"} and descriptions:
            field["value"] = "; ".join(descriptions)
            field["confidence"] = "review"
        elif field["key"] == "unit_price" and items:
            prices = [item["unit_price"] for item in items if item.get("unit_price")]
            if len(prices) == 1:
                field["value"] = prices[0]
                field["confidence"] = "review"
            elif prices:
                field["confidence"] = "review"
    return fields


ITEM_LINE = re.compile(
    r"^(?P<description>.+?)\s+(?P<quantity>\d+(?:\.\d+)?)\s*(?:x|×|@)?\s*"
    r"(?:₹|INR|Rs\.?)?\s*(?P<unit_price>\d[\d,]*(?:\.\d{1,2})?)\s+"
    r"(?:₹|INR|Rs\.?)?\s*(?P<total>\d[\d,]*(?:\.\d{1,2})?)$",
    re.IGNORECASE,
)
QTY_TOTAL_ITEM_LINE = re.compile(
    r"^(?P<description>.+?)\s+(?P<quantity>\d+(?:\.\d+)?)\s*"
    r"(?:₹|INR|Rs\.?)?\s*(?P<total>\d[\d,]*\.\d{1,2})$",
    re.IGNORECASE,
)
QTY_FIRST_ITEM_LINE = re.compile(
    r"^(?P<quantity>\d+(?:\.\d+)?)\s+(?P<description>[A-Za-z][A-Za-z0-9 &/.,-]{1,80}?)\s{2,}"
    r"(?:₹|INR|Rs\.?)?\s*(?P<total>\d[\d,]*\.\d{1,2})$",
    re.IGNORECASE,
)
TWO_COL_ITEM_LINE = re.compile(
    r"^(?P<description>[A-Za-z][A-Za-z0-9 &/.,-]{1,80}?)\s{2,}"
    r"(?:₹|INR|Rs\.?)?\s*(?P<total>\d[\d,]*\.\d{1,2})$",
    re.IGNORECASE,
)


def extract_line_items(text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    header_roles: list[str] | None = None
    summary_prefix = re.compile(
        r"^\s*(?:sub\s*total|grand\s*total|total|cash|change|tax|gst|cgst|sgst|igst|discount|"
        r"balance|amount\s*paid|payment|date|invoice|receipt\s*(?:no|number|date)|bank\s*card|approval|"
        r"\u0ca4\u0cc6\u0cb0\u0cbf\u0c97\u0cc6|\u0c92\u0c9f\u0ccd(?:\u0c9f|\u0cac)\u0cc1)(?=\s|[:=#]|$)",
        re.IGNORECASE,
    )
    for raw_line in text.splitlines():
        line = raw_line.strip()
        detected_header = _table_header_roles(line)
        if detected_header:
            header_roles = detected_header
            continue
        candidate = " ".join(line.split())
        if not candidate or summary_prefix.match(candidate):
            continue

        if header_roles:
            item = _item_from_table_row(candidate, header_roles)
            if item:
                items.append(item)
                continue

        match = ITEM_LINE.match(candidate)
        if match:
            values = match.groupdict()
            try:
                quantity = Decimal(values["quantity"])
                unit_price = Decimal(values["unit_price"].replace(",", ""))
                total = Decimal(values["total"].replace(",", ""))
            except InvalidOperation:
                continue
            if quantity <= 0 or unit_price < 0 or total < 0:
                continue
            items.append({
                "description": values["description"].strip(),
                "category": None,
                "quantity": _decimal_text(quantity),
                "unit_price": f"{unit_price:.2f}",
                "total": f"{total:.2f}",
                "confidence": "review",
            })
            continue

        match = QTY_TOTAL_ITEM_LINE.match(candidate)
        if match:
            values = match.groupdict()
            try:
                quantity = Decimal(values["quantity"])
                total = Decimal(values["total"].replace(",", ""))
            except InvalidOperation:
                continue
            if quantity > 0 and total >= 0:
                items.append({
                    "description": values["description"].strip(),
                    "category": None,
                    "quantity": _decimal_text(quantity),
                    "unit_price": None,
                    "total": f"{total:.2f}",
                    "confidence": "review",
                })
                continue

        qty_match = QTY_FIRST_ITEM_LINE.match(line)
        if qty_match:
            values = qty_match.groupdict()
            try:
                quantity = Decimal(values["quantity"])
                total = Decimal(values["total"].replace(",", ""))
            except InvalidOperation:
                continue
            if quantity > 0 and total >= 0:
                items.append({
                    "description": values["description"].strip(),
                    "category": None,
                    "quantity": _decimal_text(quantity),
                    "unit_price": None,
                    "total": f"{total:.2f}",
                    "confidence": "review",
                })
                continue

        two_col_match = TWO_COL_ITEM_LINE.match(line)
        if two_col_match:
            values = two_col_match.groupdict()
            try:
                total = Decimal(values["total"].replace(",", ""))
            except InvalidOperation:
                continue
            if total >= 0:
                items.append({
                    "description": values["description"].strip(),
                    "category": None,
                    "quantity": None,
                    "unit_price": None,
                    "total": f"{total:.2f}",
                    "confidence": "review",
                })
    return items


def _item_from_table_row(line: str, header_roles: list[str]) -> dict[str, Any] | None:
    cells = _split_table_columns(line)
    description = ""
    parsed: dict[str, str | None] = {
        "quantity": None,
        "unit_price": None,
        "total": None,
    }

    if cells and len(cells) == len(header_roles):
        for cell, role in zip(cells, header_roles):
            if role == "description":
                description = cell.strip(" :|-")
                continue
            numbers = _number_matches(cell)
            if not numbers:
                continue
            value = numbers[0][1]
            if role == "quantity":
                parsed["quantity"] = _decimal_text(value)
            elif role == "unit_price":
                parsed["unit_price"] = f"{value:.2f}"
            elif role == "total":
                parsed["total"] = f"{value:.2f}"
    else:
        numbers = _number_matches(line)
        if not numbers:
            return None
        description = line[:numbers[0][0].start()].strip(" :|-")
        numeric_roles = [role for role in header_roles if role != "description"]
        if len(numbers) != len(numeric_roles):
            if len(numbers) == 1 and numeric_roles == ["unit_price"]:
                pass
            else:
                return None
        for role, (_, value) in zip(numeric_roles[-len(numbers):], numbers):
            if role == "quantity":
                parsed["quantity"] = _decimal_text(value)
            elif role == "unit_price":
                parsed["unit_price"] = f"{value:.2f}"
            elif role == "total":
                parsed["total"] = f"{value:.2f}"

    if not description or not any(parsed.values()):
        return None
    return {
        "description": description,
        "category": None,
        **parsed,
        "confidence": "review",
    }


def legacy_field_map(fields: list[dict[str, Any]]) -> dict[str, dict[str, str | None]]:
    by_key = {field["key"]: field for field in fields}

    def convert(key: str) -> dict[str, str | None]:
        field = by_key.get(key)
        value = field.get("value") if field else None
        confidence = "extracted" if value and field["confidence"] == "high" else (
            "review" if field and field["confidence"] == "review" else "not_extracted"
        )
        return {"value": value, "confidence": confidence}

    def first_populated(*keys: str) -> dict[str, str | None]:
        for k in keys:
            if by_key.get(k, {}).get("value"):
                return convert(k)
        return convert(keys[0])

    return {
        "payer_name": first_populated("donor_name", "payer_name", "temple_name", "organization_name", "merchant_name"),
        "transaction_id": first_populated("transaction_id", "receipt_number"),
        "transaction_date": first_populated("receipt_date", "date", "transaction_date"),
        "amount": first_populated("amount_in_digits", "total_amount", "amount"),
        "payment_method": convert("payment_method"),
        "reference_number": first_populated("reference_number", "receipt_number"),
    }


def parse_date(value: str) -> datetime | None:
    normalized = _normalize_date(value)
    if normalized is None:
        return None
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


EXTRA_SECTION_FIELDS = [
    ("merchant_address", "Address", "merchant_information", "text", r"address|addr\.?"),
    ("contact_details", "Contact details", "merchant_information", "text", r"tel(?:ephone|p)?|phone|mob(?:ile)?|contact|ph\.?"),
    ("gst_number", "GST / Tax ID", "merchant_information", "text", r"gstin|gst\s*(?:no\.?|number|id)|tin|vat\s*(?:no\.?|id)"),
    ("receipt_number", "Receipt number", "transaction_information", "text", r"receipt\s*(?:no\.?|number|#)|rcpt\s*(?:no\.?|#)"),
    ("invoice_number", "Invoice number", "transaction_information", "text", r"invoice\s*(?:no\.?|number|#)|inv\s*(?:no\.?|#)|bill\s*(?:no\.?|#)"),
    ("time", "Time", "transaction_information", "text", r"time"),
    ("subtotal", "Subtotal", "financial_summary", "currency", r"sub\s*total"),
    ("discount", "Discount", "financial_summary", "currency", r"discount|disc\.?"),
]


def organize_extraction_sections(
    text: str,
    fields: list[dict[str, Any]],
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    result_fields = [dict(field) for field in fields]
    existing_keys = {field["key"] for field in result_fields}

    for key, label, section, data_type, aliases in EXTRA_SECTION_FIELDS:
        if key in existing_keys:
            continue
        candidates = _unique_labeled_values(text, aliases)
        if not candidates:
            continue
        raw_val = candidates[0]
        value = _amount_from_label(raw_val) if data_type == "currency" else raw_val
        if value:
            result_fields.append({
                "key": key,
                "label": label,
                "section": section,
                "value": value,
                "confidence": "review",
            })
            existing_keys.add(key)

    known_fragments = {
        str(field["value"]).casefold()
        for field in result_fields
        if field.get("value")
    }
    for item in items:
        if item.get("description"):
            known_fragments.add(item["description"].casefold())

    unclassified_lines: list[str] = []
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split()).strip()
        if not line or _is_table_header(line):
            continue
        lowered = line.casefold()
        if any(fragment in lowered for fragment in known_fragments if len(fragment) >= 3):
            continue
        unclassified_lines.append(line)

    if unclassified_lines and "other_extracted_information" not in existing_keys:
        result_fields.append({
            "key": "other_extracted_information",
            "label": "Other Extracted Information",
            "section": "other_extracted_information",
            "value": "\n".join(unclassified_lines),
            "confidence": "review",
        })

    return result_fields


_EN_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventeen_": 17, "seventy": 70, "eighty": 80, "ninety": 90,
}
_EN_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000}

_KN_NUMBERS = {
    "ಒಂದು": 1, "ಒಂದ": 1,
    "ಎರಡು": 2, "ಇನ್ನೂರು": 200, "ಇನ್ನೂರ": 200,
    "ಮೂರು": 3, "ಮುನ್ನೂರು": 300, "ಮುನ್ನೂರ": 300,
    "ನಾಲ್ಕು": 4, "ನಾನೂರು": 400, "ನಾನೂರ": 400,
    "ಐದು": 5, "ಐನೂರು": 500, "ಐನೂರ": 500,
    "ಆರು": 6, "ಆರುನೂರು": 600, "ಆರ್ನೂರು": 600,
    "ಏಳು": 7, "ಏಳುನೂರು": 700, "ಏಳ್ನೂರು": 700,
    "ಎಂಟು": 8, "ಎಂಟುನೂರು": 800, "ಎಂಟು ನೂರು": 800,
    "ಒಂಬತ್ತು": 9, "ಒಂಬೈನೂರು": 900,
    "ಹತ್ತು": 10, "ಹನ್ನೊಂದು": 11, "ಹನ್ನೆರಡು": 12, "ಹದಿಮೂರು": 13, "ಹದಿನಾಲ್ಕು": 14,
    "ಹದಿನೈದು": 15, "ಹದಿನಾರು": 16, "ಹದಿನೇಳು": 17, "ಹದಿನೆಂಟು": 18, "ಹತ್ತೊಂಬತ್ತು": 19,
    "ಇಪ್ಪತ್ತು": 20, "ಮೂವತ್ತು": 30, "ನಲವತ್ತು": 40, "ಐವತ್ತು": 50,
    "ಅರವತ್ತು": 60, "ಎಪ್ಪತ್ತು": 70, "ಎಂಬತ್ತು": 80, "ತೊಂಬತ್ತು": 90,
}
_KN_SCALES = {
    "ನೂರು": 100, "ನೂರ": 100,
    "ಸಾವಿರ": 1000, "ಸಾವಿರದ": 1000,
    "ಲಕ್ಷ": 100000, "ಲಕ್ಷದ": 100000,
}


def parse_amount_in_words(value: str | None) -> Decimal | None:
    if not value or not value.strip():
        return None
    cleaned = re.sub(r"[,.\-–—()/]", " ", value.strip())
    tokens = [tok.strip() for tok in cleaned.split() if tok.strip()]
    if not tokens:
        return None

    total = 0
    current = 0
    matched = False

    for token in tokens:
        low = token.casefold()
        if low in {"rupees", "rupee", "rs", "only", "and", "ಮಾತ್ರ", "ರೂಪಾಯಿ", "ರೂಪಾಯಿಗಳು"}:
            continue
        if low in _EN_UNITS:
            current += _EN_UNITS[low]
            matched = True
        elif low in _EN_SCALES:
            scale = _EN_SCALES[low]
            if current == 0:
                current = 1
            current *= scale
            if scale >= 1000:
                total += current
                current = 0
            matched = True
        elif token in _KN_NUMBERS:
            val = _KN_NUMBERS[token]
            current += val
            matched = True
        elif token in _KN_SCALES:
            scale = _KN_SCALES[token]
            if current == 0:
                current = 1
            current *= scale
            if scale >= 1000:
                total += current
                current = 0
            matched = True

    result = total + current
    if not matched or result <= 0:
        return None
    return Decimal(result).quantize(Decimal("0.01"))


def reconcile_amount_fields(fields: list[dict[str, Any]], warnings: list[str]) -> None:
    digit_field = next(
        (f for f in fields if f.get("key") in {"amount_in_digits", "total_amount", "amount"}),
        None,
    )
    words_field = next(
        (f for f in fields if f.get("key") == "amount_in_words"),
        None,
    )
    if not words_field or not words_field.get("value"):
        return
    words_amount = parse_amount_in_words(str(words_field["value"]))
    if words_amount is None:
        return

    if digit_field and digit_field.get("value"):
        text_val = re.sub(r"/-\s*$", "", str(digit_field["value"]).strip())
        cleaned = re.sub(r"[^\d,.-]", "", text_val).replace(",", "").lstrip(".").rstrip(".-")
        try:
            digit_amount = Decimal(cleaned).quantize(Decimal("0.01"))
        except InvalidOperation:
            digit_amount = None
        if digit_amount is not None and digit_amount != words_amount:
            digit_field["confidence"] = "review"
            warnings.append(
                f"Numeric amount (₹{digit_amount:.2f}) differs from amount in words (₹{words_amount:.2f}); marked for review."
            )
    elif digit_field is not None:
        warnings.append(
            f"Numeric amount was not recognized; amount in words suggests ₹{words_amount:.2f} (marked for manual review)."
        )
