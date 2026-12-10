from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    gemini_ocr_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    receipts = relationship("Receipt", back_populates="user", cascade="all, delete-orphan")
    receipt_batches = relationship("ReceiptBatch", back_populates="user", cascade="all, delete-orphan")
    transactions = relationship("Transaction", back_populates="user", cascade="all, delete-orphan")
    extraction_templates = relationship(
        "ExtractionTemplate", back_populates="user", cascade="all, delete-orphan"
    )
    categories = relationship("Category", back_populates="user", cascade="all, delete-orphan")
    entity_groups = relationship("EntityGroup", back_populates="user", cascade="all, delete-orphan")


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    color: Mapped[str] = mapped_column(String(7), default="#2859e8", nullable=False)
    fields_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="categories")
    receipts = relationship("Receipt", back_populates="category")
    entity_groups = relationship("EntityGroup", back_populates="category")
    transactions = relationship("Transaction", back_populates="category")


class EntityGroup(Base):
    __tablename__ = "entity_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_missing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    user = relationship("User", back_populates="entity_groups")
    category = relationship("Category", back_populates="entity_groups")
    receipts = relationship("Receipt", back_populates="entity_group")


class ReceiptBatch(Base):
    __tablename__ = "receipt_batches"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    processing_status: Mapped[str] = mapped_column(String(40), default="uploaded", nullable=False)
    source_pdf_path: Mapped[str] = mapped_column(Text, nullable=False)
    report_pdf_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="receipt_batches")
    receipts = relationship("Receipt", back_populates="batch")


def indian_financial_year_label(dt: datetime | None) -> str | None:
    """Return Indian FY label (e.g. 'FY 2026/27' for 1 Apr 2026 - 31 Mar 2027), or None if missing."""
    if dt is None:
        return None
    fy_start = dt.year if dt.month >= 4 else dt.year - 1
    fy_end_short = (fy_start + 1) % 100
    return f"FY {fy_start}/{fy_end_short:02d}"


class Receipt(Base):
    __tablename__ = "receipts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    upload_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    processing_status: Mapped[str] = mapped_column(String(50), default="uploaded")
    batch_id: Mapped[str | None] = mapped_column(
        ForeignKey("receipt_batches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    batch_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    entity_group_id: Mapped[int | None] = mapped_column(
        ForeignKey("entity_groups.id", ondelete="SET NULL"), nullable=True, index=True
    )

    user = relationship("User", back_populates="receipts")
    batch = relationship("ReceiptBatch", back_populates="receipts")
    category = relationship("Category", back_populates="receipts")
    entity_group = relationship("EntityGroup", back_populates="receipts")
    transactions = relationship("Transaction", back_populates="receipt")
    extraction = relationship(
        "ReceiptExtraction",
        back_populates="receipt",
        cascade="all, delete-orphan",
        uselist=False,
    )

    @property
    def category_name(self) -> str | None:
        return self.category.name if self.category else None

    @property
    def entity_name(self) -> str | None:
        return self.entity_group.name if self.entity_group else None

    @property
    def entity_missing(self) -> bool:
        return bool(self.entity_group.is_missing) if self.entity_group else False

    @property
    def transaction_date(self) -> datetime | None:
        if self.extraction and self.extraction.extracted_date is not None:
            return self.extraction.extracted_date
        return None

    @property
    def financial_year(self) -> str | None:
        return indian_financial_year_label(self.upload_date)


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    receipt_id: Mapped[int | None] = mapped_column(ForeignKey("receipts.id"), nullable=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    payer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    transaction_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    transaction_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    payment_method: Mapped[str | None] = mapped_column(String(100), nullable=True)
    reference_number: Mapped[str | None] = mapped_column(String(255), nullable=True)
    duplicate_status: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="transactions")
    receipt = relationship("Receipt", back_populates="transactions")
    category = relationship("Category", back_populates="transactions")

    @property
    def category_name(self) -> str | None:
        return self.category.name if self.category else None

    @property
    def financial_year(self) -> str | None:
        return indian_financial_year_label(self.transaction_date)


class ExtractionTemplate(Base):
    __tablename__ = "extraction_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    document_type: Mapped[str] = mapped_column(String(80), default="receipt", nullable=False)
    fields_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    user = relationship("User", back_populates="extraction_templates")


class ReceiptExtraction(Base):
    __tablename__ = "receipt_extractions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    receipt_id: Mapped[int] = mapped_column(
        ForeignKey("receipts.id"), unique=True, nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    template_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    engine: Mapped[str] = mapped_column(String(40), default="tesseract", nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="needs_review", nullable=False)
    fields_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    warnings_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    extracted_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True, index=True)
    extracted_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    extracted_merchant: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    extracted_donor: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    extracted_receipt_number: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    extracted_payment_method: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    receipt = relationship("Receipt", back_populates="extraction")
    items = relationship(
        "ReceiptLineItem", back_populates="extraction", cascade="all, delete-orphan"
    )


class ReceiptLineItem(Base):
    __tablename__ = "receipt_line_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    extraction_id: Mapped[int] = mapped_column(
        ForeignKey("receipt_extractions.id"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    quantity: Mapped[str | None] = mapped_column(String(80), nullable=True)
    unit_price: Mapped[str | None] = mapped_column(String(80), nullable=True)
    total: Mapped[str | None] = mapped_column(String(80), nullable=True)
    confidence: Mapped[str] = mapped_column(String(20), default="review", nullable=False)

    extraction = relationship("ReceiptExtraction", back_populates="items")
