from difflib import SequenceMatcher
import json
import re
from typing import Any

from sqlalchemy.orm import Session

from ..models import EntityGroup, Receipt, ReceiptExtraction
from .category_fields import parse_category_fields_json, sync_extraction_summary_columns


UNKNOWN_ENTITY_KEY = "__unknown_entity__"
UNKNOWN_ENTITY_LABEL = "Unknown Entity"

ENTITY_KEY_PRIORITY = (
    "temple_name",
    "organization_name",
    "merchant_name",
    "vendor_name",
    "shop_name",
    "store_name",
    "restaurant_name",
    "hospital_name",
    "clinic_name",
    "pharmacy_name",
    "agency_name",
    "company_name",
    "entity_name",
)

ADDRESS_KEY_PRIORITY = (
    "temple_address",
    "merchant_address",
    "vendor_address",
    "store_address",
    "address",
    "location",
)


def normalize_entity_name(text: str) -> str:
    cleaned = re.sub(r"[?.,;:!\"'()\[\]{}/\\\-–—]+", " ", (text or "").casefold())
    return " ".join(cleaned.split())


def _extract_pin_code(text: str) -> str | None:
    match = re.search(r"\b(\d{6})\b", text or "")
    return match.group(1) if match else None


def _clean_score(text: str) -> tuple[int, int, int, int]:
    stripped = text.strip()
    has_mixed_case = int(any(c.islower() for c in stripped) and any(c.isupper() for c in stripped))
    clean_spacing = int("  " not in stripped and not stripped.endswith("."))
    return (-stripped.count("?"), has_mixed_case, clean_spacing, len(stripped))


def _field_lookup(fields: list[dict[str, Any]], *keys: str) -> str | None:
    by_key = {str(field.get("key", "")).casefold(): field for field in fields}
    for key in keys:
        field = by_key.get(key.casefold())
        if field and field.get("value") and str(field["value"]).strip():
            return str(field["value"]).strip()
    return None


def _category_entity_keys(receipt: Receipt) -> list[str]:
    keys: list[str] = []
    category = receipt.category
    if category:
        lowered = category.name.casefold()
        if "temple" in lowered:
            keys.extend(["temple_name", "merchant_name", "organization_name"])
        elif "donation" in lowered or "charity" in lowered:
            keys.extend(["organization_name", "temple_name", "merchant_name"])
        elif any(word in lowered for word in ("vegetable", "grocery", "shopping", "restaurant", "medical", "travel")):
            keys.extend(["merchant_name", "vendor_name", "shop_name", "store_name"])

        configured = parse_category_fields_json(getattr(category, "fields_json", None))
        for cfg in configured:
            key = str(cfg.get("key", "")).strip()
            label = str(cfg.get("label", "")).casefold()
            if key and any(
                token in f"{key.casefold()} {label}"
                for token in ("temple", "merchant", "vendor", "shop", "store", "organization", "trust", "clinic", "hospital", "restaurant", "entity", "company")
            ) and "address" not in key.casefold():
                keys.append(key)

    for fallback_key in ENTITY_KEY_PRIORITY:
        if fallback_key not in keys:
            keys.append(fallback_key)
    return keys


def extract_entity_identity(receipt: Receipt, fields: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    entity_keys = _category_entity_keys(receipt)
    entity_name = _field_lookup(fields, *entity_keys)
    address = _field_lookup(fields, *ADDRESS_KEY_PRIORITY)
    if not entity_name and receipt.extraction and receipt.extraction.extracted_merchant:
        entity_name = receipt.extraction.extracted_merchant.strip() or None
    return entity_name, address


def _entities_match(
    candidate_name: str,
    candidate_address: str | None,
    existing: EntityGroup,
) -> bool:
    if existing.is_missing or existing.normalized_name == UNKNOWN_ENTITY_KEY:
        return False
    norm_name = normalize_entity_name(candidate_name)
    norm_addr = normalize_entity_name(candidate_address or "")
    existing_name = existing.normalized_name
    existing_addr = normalize_entity_name(existing.address or "")

    pin = _extract_pin_code(candidate_address or "") or _extract_pin_code(candidate_name)
    existing_pin = _extract_pin_code(existing.address or "") or _extract_pin_code(existing.name)

    if pin and existing_pin and pin != existing_pin:
        return False

    name_sim = SequenceMatcher(None, norm_name, existing_name).ratio()
    addr_sim = (
        SequenceMatcher(None, norm_addr, existing_addr).ratio()
        if norm_addr and existing_addr
        else 0.0
    )
    same_name = norm_name == existing_name
    compatible_addr = (
        not norm_addr
        or not existing_addr
        or norm_addr == existing_addr
        or addr_sim >= 0.72
    )
    same_pin_and_addr = bool(pin and existing_pin and pin == existing_pin and addr_sim >= 0.68)

    if same_name and compatible_addr:
        return True
    if name_sim >= 0.78 and compatible_addr:
        return True
    if name_sim >= 0.65 and same_pin_and_addr:
        return True
    return False


def _cleanup_empty_group(db: Session, previous_group_id: int | None, current_group_id: int) -> None:
    if previous_group_id is None or previous_group_id == current_group_id:
        return
    remaining = db.query(Receipt.id).filter(Receipt.entity_group_id == previous_group_id).first()
    if remaining is None:
        old_group = db.get(EntityGroup, previous_group_id)
        if old_group is not None:
            db.delete(old_group)


def assign_receipt_entity_group(
    db: Session,
    user_id: int,
    receipt: Receipt,
    fields: list[dict[str, Any]],
) -> EntityGroup:
    previous_group_id = receipt.entity_group_id
    entity_name, address = extract_entity_identity(receipt, fields)
    existing_groups = (
        db.query(EntityGroup)
        .filter(
            EntityGroup.user_id == user_id,
            EntityGroup.category_id == receipt.category_id,
        )
        .order_by(EntityGroup.id)
        .all()
    )

    target_group: EntityGroup | None = None
    if not entity_name:
        target_group = next(
            (g for g in existing_groups if g.is_missing or g.normalized_name == UNKNOWN_ENTITY_KEY),
            None,
        )
        if target_group is None:
            target_group = EntityGroup(
                user_id=user_id,
                category_id=receipt.category_id,
                name=UNKNOWN_ENTITY_LABEL,
                normalized_name=UNKNOWN_ENTITY_KEY,
                address=None,
                is_missing=True,
            )
            db.add(target_group)
            db.flush()
    else:
        for group in existing_groups:
            if _entities_match(entity_name, address, group):
                target_group = group
                if _clean_score(entity_name) > _clean_score(group.name):
                    group.name = entity_name
                    group.normalized_name = normalize_entity_name(entity_name)
                if address and (not group.address or _clean_score(address) > _clean_score(group.address)):
                    group.address = address
                break

        if target_group is None:
            target_group = EntityGroup(
                user_id=user_id,
                category_id=receipt.category_id,
                name=entity_name,
                normalized_name=normalize_entity_name(entity_name),
                address=address,
                is_missing=False,
            )
            db.add(target_group)
            db.flush()

    receipt.entity_group_id = target_group.id
    receipt.entity_group = target_group
    db.flush()
    _cleanup_empty_group(db, previous_group_id, target_group.id)
    return target_group


def update_receipt_entity_name(
    db: Session,
    user_id: int,
    receipt: Receipt,
    new_name: str,
) -> EntityGroup:
    cleaned_name = new_name.strip()
    fields: list[dict[str, Any]] = []
    extraction: ReceiptExtraction | None = receipt.extraction
    if extraction is not None:
        try:
            fields = json.loads(extraction.fields_json or "[]")
        except (TypeError, ValueError):
            fields = []

        preferred_keys = _category_entity_keys(receipt)
        updated = False
        for key in preferred_keys:
            for field in fields:
                if str(field.get("key", "")).casefold() == key.casefold():
                    field["value"] = cleaned_name
                    field["confidence"] = "manual"
                    updated = True
                    break
            if updated:
                break

        if not updated:
            default_key = preferred_keys[0] if preferred_keys else "merchant_name"
            default_label = (
                "Temple Name"
                if default_key == "temple_name"
                else "Organization / Trust Name"
                if default_key == "organization_name"
                else "Merchant / Shop Name"
            )
            fields.insert(0, {
                "key": default_key,
                "label": default_label,
                "section": "merchant_information",
                "value": cleaned_name,
                "confidence": "manual",
            })

        extraction.fields_json = json.dumps(fields, ensure_ascii=False)
        extraction.extracted_merchant = cleaned_name
        sync_extraction_summary_columns(extraction, fields)
    else:
        default_key = _category_entity_keys(receipt)[0]
        fields = [{"key": default_key, "label": "Entity Name", "value": cleaned_name}]

    return assign_receipt_entity_group(db, user_id, receipt, fields)
