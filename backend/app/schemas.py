from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    email: str
    gemini_ocr_enabled: bool = False
    created_at: datetime


class UserPreferencesUpdate(BaseModel):
    gemini_ocr_enabled: bool


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ReceiptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    original_filename: str
    upload_date: datetime
    processing_status: str
    batch_id: str | None = None
    batch_order: int | None = None
    category_id: int | None = None
    category_name: str | None = None
    entity_group_id: int | None = None
    entity_name: str | None = None
    entity_missing: bool = False
    transaction_date: datetime | None = None
    financial_year: str | None = None


class CategoryFieldDefinition(BaseModel):
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=100)
    data_type: Literal["text", "number", "currency", "date"] = "text"
    enabled: bool = True
    required: bool = False
    display_order: int = Field(default=1, ge=0, le=500)
    extract_by_ocr: bool = True
    editable: bool = True
    description: str = Field(default="", max_length=500)
    synonyms: list[str] = Field(default_factory=list, max_length=20)


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    color: str = Field(default="#2859e8", pattern=r"^#[0-9A-Fa-f]{6}$")
    fields: list[CategoryFieldDefinition] | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def unique_field_keys(self):
        if self.fields:
            keys = [field.key for field in self.fields]
            if len(keys) != len(set(keys)):
                raise ValueError("Field keys must be unique within a category")
        return self


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    fields: list[CategoryFieldDefinition] | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def unique_field_keys(self):
        if self.fields:
            keys = [field.key for field in self.fields]
            if len(keys) != len(set(keys)):
                raise ValueError("Field keys must be unique within a category")
        return self


class CategoryFieldsUpdate(BaseModel):
    fields: list[CategoryFieldDefinition] = Field(max_length=50)

    @model_validator(mode="after")
    def unique_field_keys(self):
        keys = [field.key for field in self.fields]
        if len(keys) != len(set(keys)):
            raise ValueError("Field keys must be unique within a category")
        return self


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str
    color: str
    fields: list[CategoryFieldDefinition] = Field(default_factory=list)
    created_at: datetime


class ReceiptFilterSummary(BaseModel):
    matching_receipts: int
    total_amount: Decimal
    highest_amount: Decimal | None = None
    lowest_amount: Decimal | None = None
    unique_donors: int


class ReceiptCategoryUpdate(BaseModel):
    category_id: int | None = None


class ReceiptEntityUpdate(BaseModel):
    entity_name: str = Field(min_length=1, max_length=255)


class EntityGroupHierarchyNode(BaseModel):
    entity_group_id: int | None = None
    entity_name: str
    address: str | None = None
    is_missing: bool = False
    receipt_count: int
    receipts: list[ReceiptOut] = Field(default_factory=list)


class CategoryHierarchyNode(BaseModel):
    category_id: int | None = None
    category_name: str
    color: str = "#64748b"
    receipt_count: int
    entities: list[EntityGroupHierarchyNode] = Field(default_factory=list)


class FinancialYearHierarchyNode(BaseModel):
    financial_year: str
    receipt_count: int
    categories: list[CategoryHierarchyNode] = Field(default_factory=list)


class ReceiptHierarchyOut(BaseModel):
    total_receipts: int
    available_financial_years: list[str] = Field(default_factory=list)
    financial_years: list[FinancialYearHierarchyNode] = Field(default_factory=list)
    categories: list[CategoryHierarchyNode] = Field(default_factory=list)


class TransactionBase(BaseModel):
    receipt_id: int | None = None
    category_id: int | None = None
    payer_name: str | None = Field(default=None, max_length=255)
    transaction_id: str | None = Field(default=None, max_length=255)
    amount: Decimal = Field(gt=0, decimal_places=2)
    transaction_date: datetime
    payment_method: str | None = Field(default=None, max_length=100)
    reference_number: str | None = Field(default=None, max_length=255)


class TransactionCreate(TransactionBase):
    pass


class TransactionUpdate(BaseModel):
    receipt_id: int | None = None
    category_id: int | None = None
    payer_name: str | None = Field(default=None, max_length=255)
    transaction_id: str | None = Field(default=None, max_length=255)
    amount: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    transaction_date: datetime | None = None
    payment_method: str | None = Field(default=None, max_length=100)
    reference_number: str | None = Field(default=None, max_length=255)


class TransactionOut(TransactionBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    category_name: str | None = None
    financial_year: str | None = None
    duplicate_status: bool
    created_at: datetime


class OcrField(BaseModel):
    value: str | None = None
    confidence: str = "not_extracted"


class ExtractionFieldDefinition(BaseModel):
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=100)
    data_type: Literal["text", "number", "currency", "date"] = "text"
    enabled: bool = True
    description: str = Field(default="", max_length=500)
    synonyms: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("synonyms")
    @classmethod
    def unique_synonyms(cls, values: list[str]) -> list[str]:
        unique_values = []
        seen = set()
        for value in values:
            synonym = value.strip()
            normalized = synonym.casefold()
            if synonym and normalized not in seen:
                unique_values.append(synonym)
                seen.add(normalized)
        return unique_values


class ExtractionTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    document_type: str = Field(default="receipt", min_length=1, max_length=80)
    fields: list[ExtractionFieldDefinition] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def unique_field_keys(self):
        keys = [field.key for field in self.fields]
        if len(keys) != len(set(keys)):
            raise ValueError("Field keys must be unique within a template")
        if not any(field.enabled for field in self.fields):
            raise ValueError("At least one extraction field must be enabled")
        return self


class ExtractionTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    document_type: str | None = Field(default=None, min_length=1, max_length=80)
    fields: list[ExtractionFieldDefinition] | None = Field(default=None, min_length=1, max_length=40)

    @model_validator(mode="after")
    def unique_field_keys(self):
        if self.fields is not None:
            keys = [field.key for field in self.fields]
            if len(keys) != len(set(keys)):
                raise ValueError("Field keys must be unique within a template")
            if not any(field.enabled for field in self.fields):
                raise ValueError("At least one extraction field must be enabled")
        return self


class ExtractionTemplateOut(BaseModel):
    id: int
    name: str
    document_type: str
    fields: list[ExtractionFieldDefinition]
    created_at: datetime
    updated_at: datetime


class ExtractedField(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=100)
    section: str = Field(default="other_extracted_information", max_length=64)
    value: str | None = Field(default=None, max_length=10000)
    confidence: Literal["high", "review", "not_found", "manual"] = "not_found"


class ReceiptLineItemData(BaseModel):
    description: str = Field(default="", max_length=500)
    category: str | None = Field(default=None, max_length=255)
    quantity: str | None = Field(default=None, max_length=80)
    unit_price: str | None = Field(default=None, max_length=80)
    total: str | None = Field(default=None, max_length=80)
    confidence: Literal["high", "review", "manual"] = "review"


class OcrResult(BaseModel):
    receipt_id: int
    processing_status: str
    extracted_text: str | None = None
    payer_name: OcrField = Field(default_factory=OcrField)
    transaction_id: OcrField = Field(default_factory=OcrField)
    transaction_date: OcrField = Field(default_factory=OcrField)
    amount: OcrField = Field(default_factory=OcrField)
    payment_method: OcrField = Field(default_factory=OcrField)
    reference_number: OcrField = Field(default_factory=OcrField)
    fields: list[ExtractedField] = Field(default_factory=list)
    items: list[ReceiptLineItemData] = Field(default_factory=list)
    engine: str | None = None
    warnings: list[str] = Field(default_factory=list)
    template_id: int | None = None
    saved: bool = False
    message: str | None = None


class OcrBatchResult(BaseModel):
    batch_id: str
    processing_status: str
    results: list[OcrResult]


class ReceiptBatchItemOut(BaseModel):
    receipt: ReceiptOut
    extraction: OcrResult | None = None


class ReceiptBatchOut(BaseModel):
    batch_id: str
    processing_status: str
    created_at: datetime
    report_available: bool
    receipts: list[ReceiptBatchItemOut]


class ReceiptBatchSummary(BaseModel):
    batch_id: str
    processing_status: str
    created_at: datetime
    receipt_count: int
    report_available: bool


class SaveReceiptExtraction(BaseModel):
    fields: list[ExtractedField] = Field(max_length=100)
    items: list[ReceiptLineItemData] = Field(max_length=500)
    template_id: int | None = None


class ReceiptPdfRequest(BaseModel):
    receipt_ids: list[int] | None = Field(default=None, min_length=1, max_length=5000)
    category_id: int | None = Field(default=None, gt=0)
    entity_group_id: int | None = Field(default=None, gt=0)
    uncategorized: bool = False
    date_from: datetime | None = None
    date_to: datetime | None = None
    month: int | None = Field(default=None, ge=1, le=12)
    year: int | None = Field(default=None, ge=2000, le=2100)
    amount: Decimal | None = Field(default=None, ge=0)
    amount_min: Decimal | None = Field(default=None, ge=0)
    amount_max: Decimal | None = Field(default=None, ge=0)
    merchant: str | None = Field(default=None, max_length=255)
    donor: str | None = Field(default=None, max_length=255)
    receipt_number: str | None = Field(default=None, max_length=120)
    payment_method: str | None = Field(default=None, max_length=100)
    product: str | None = Field(default=None, max_length=255)
    status_filter: str | None = Field(default=None, max_length=50)
    include_raw_text: bool = False

    @model_validator(mode="after")
    def validate_receipt_scope(self):
        if self.receipt_ids and len(self.receipt_ids) != len(set(self.receipt_ids)):
            raise ValueError("Receipt IDs must be unique")
        if self.category_id is not None and self.uncategorized:
            raise ValueError("Choose either a category or uncategorized receipts")
        if not self.receipt_ids and not any((
            self.category_id is not None,
            self.entity_group_id is not None,
            self.uncategorized,
            self.date_from,
            self.date_to,
            self.month,
            self.year,
            self.amount is not None,
            self.amount_min is not None,
            self.amount_max is not None,
            self.merchant,
            self.donor,
            self.receipt_number,
            self.payment_method,
            self.product,
            self.status_filter,
        )):
            raise ValueError("Choose receipt IDs, a category, or a date range")
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must be before date_to")
        if self.amount_min is not None and self.amount_max is not None and self.amount_min > self.amount_max:
            raise ValueError("amount_min must not exceed amount_max")
        return self


class ReceiptExcelRequest(ReceiptPdfRequest):
    pass


class ConsolidatedPdfRequest(BaseModel):
    receipt_ids: list[int] | None = Field(default=None, min_length=1, max_length=200)
    batch_id: str | None = Field(default=None, min_length=32, max_length=32)
    include_raw_text: bool = False
    batch_title: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_scope(self):
        if self.batch_id and self.receipt_ids:
            raise ValueError("Choose either a batch or receipt IDs")
        if not self.batch_id and not self.receipt_ids:
            raise ValueError("A batch ID or receipt IDs are required")
        if self.receipt_ids and len(self.receipt_ids) != len(set(self.receipt_ids)):
            raise ValueError("Receipt IDs must be unique")
        return self
