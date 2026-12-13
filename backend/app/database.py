import os
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.orm import declarative_base, sessionmaker


BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATABASE_URL = f"sqlite:///{BACKEND_DIR / 'app.db'}"
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)


def _resolve_database_url(database_url: str) -> URL:
    normalized = database_url.strip()
    if normalized.startswith("postgres://"):
        normalized = "postgresql+psycopg://" + normalized[len("postgres://") :]
    elif normalized.startswith("postgresql://"):
        normalized = "postgresql+psycopg://" + normalized[len("postgresql://") :]
    resolved_url = make_url(normalized)
    if (
        resolved_url.get_backend_name() == "sqlite"
        and resolved_url.database
        and resolved_url.database != ":memory:"
        and not Path(resolved_url.database).is_absolute()
    ):
        resolved_url = resolved_url.set(
            database=str((BACKEND_DIR / resolved_url.database).resolve())
        )
    return resolved_url


_database_url = _resolve_database_url(DATABASE_URL)
DATABASE_URL = _database_url.render_as_string(hide_password=False)

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(_database_url, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def upgrade_schema(target_engine: Engine = engine) -> None:
    """Apply additive schema changes while preserving existing receipt records."""
    Base.metadata.create_all(bind=target_engine)
    if target_engine.dialect.name != "sqlite":
        with target_engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_categories_user_lower_name "
                    "ON categories(user_id, lower(trim(name)))"
                )
            )
        return
    inspector = inspect(target_engine)
    receipt_columns = {column["name"] for column in inspector.get_columns("receipts")}
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    category_columns = {column["name"] for column in inspector.get_columns("categories")}
    extraction_columns = {column["name"] for column in inspector.get_columns("receipt_extractions")}
    transaction_columns = {column["name"] for column in inspector.get_columns("transactions")}
    with target_engine.begin() as connection:
        if "fields_json" not in category_columns:
            connection.execute(
                text("ALTER TABLE categories ADD COLUMN fields_json TEXT NOT NULL DEFAULT '[]'")
            )
        if "extracted_amount" not in extraction_columns:
            connection.execute(
                text("ALTER TABLE receipt_extractions ADD COLUMN extracted_amount NUMERIC(14, 2)")
            )
        if "extracted_date" not in extraction_columns:
            connection.execute(
                text("ALTER TABLE receipt_extractions ADD COLUMN extracted_date DATETIME")
            )
        if "extracted_merchant" not in extraction_columns:
            connection.execute(
                text("ALTER TABLE receipt_extractions ADD COLUMN extracted_merchant VARCHAR(255)")
            )
        if "extracted_donor" not in extraction_columns:
            connection.execute(
                text("ALTER TABLE receipt_extractions ADD COLUMN extracted_donor VARCHAR(255)")
            )
        if "extracted_receipt_number" not in extraction_columns:
            connection.execute(
                text("ALTER TABLE receipt_extractions ADD COLUMN extracted_receipt_number VARCHAR(120)")
            )
        if "extracted_payment_method" not in extraction_columns:
            connection.execute(
                text("ALTER TABLE receipt_extractions ADD COLUMN extracted_payment_method VARCHAR(100)")
            )
        if "category_id" not in receipt_columns:
            connection.execute(
                text(
                    "ALTER TABLE receipts ADD COLUMN category_id INTEGER "
                    "REFERENCES categories(id) ON DELETE SET NULL"
                )
            )
        if "entity_group_id" not in receipt_columns:
            connection.execute(
                text(
                    "ALTER TABLE receipts ADD COLUMN entity_group_id INTEGER "
                    "REFERENCES entity_groups(id) ON DELETE SET NULL"
                )
            )
        if "batch_id" not in receipt_columns:
            connection.execute(
                text(
                    "ALTER TABLE receipts ADD COLUMN batch_id VARCHAR(32) "
                    "REFERENCES receipt_batches(id) ON DELETE SET NULL"
                )
            )
        if "batch_order" not in receipt_columns:
            connection.execute(text("ALTER TABLE receipts ADD COLUMN batch_order INTEGER"))
        if "gemini_ocr_enabled" not in user_columns:
            connection.execute(
                text("ALTER TABLE users ADD COLUMN gemini_ocr_enabled BOOLEAN NOT NULL DEFAULT 0")
            )
        if "category_id" not in transaction_columns:
            connection.execute(
                text(
                    "ALTER TABLE transactions ADD COLUMN category_id INTEGER "
                    "REFERENCES categories(id) ON DELETE SET NULL"
                )
            )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_transactions_category_id ON transactions(category_id)")
        )
        # Consolidate any duplicate 'Added Transactions' categories per user before enforcing uniqueness
        dup_groups = connection.execute(
            text(
                "SELECT user_id, MIN(id) AS canonical_id "
                "FROM categories "
                "WHERE lower(trim(name)) = 'added transactions' "
                "GROUP BY user_id HAVING COUNT(*) > 1"
            )
        ).fetchall()
        for uid, canonical_id in dup_groups:
            connection.execute(
                text(
                    "UPDATE transactions SET category_id = :canonical_id "
                    "WHERE user_id = :uid AND category_id IN ("
                    "SELECT id FROM categories WHERE user_id = :uid "
                    "AND lower(trim(name)) = 'added transactions' AND id != :canonical_id)"
                ),
                {"canonical_id": canonical_id, "uid": uid},
            )
            connection.execute(
                text(
                    "UPDATE receipts SET category_id = :canonical_id "
                    "WHERE user_id = :uid AND category_id IN ("
                    "SELECT id FROM categories WHERE user_id = :uid "
                    "AND lower(trim(name)) = 'added transactions' AND id != :canonical_id)"
                ),
                {"canonical_id": canonical_id, "uid": uid},
            )
            connection.execute(
                text(
                    "UPDATE entity_groups SET category_id = :canonical_id "
                    "WHERE user_id = :uid AND category_id IN ("
                    "SELECT id FROM categories WHERE user_id = :uid "
                    "AND lower(trim(name)) = 'added transactions' AND id != :canonical_id)"
                ),
                {"canonical_id": canonical_id, "uid": uid},
            )
            connection.execute(
                text(
                    "DELETE FROM categories WHERE user_id = :uid "
                    "AND lower(trim(name)) = 'added transactions' AND id != :canonical_id"
                ),
                {"canonical_id": canonical_id, "uid": uid},
            )
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_categories_user_lower_name "
                "ON categories(user_id, lower(trim(name)))"
            )
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipts_category_id ON receipts(category_id)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipts_entity_group_id ON receipts(entity_group_id)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipts_batch_id ON receipts(batch_id)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipt_batches_user_id ON receipt_batches(user_id)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipt_extractions_extracted_amount ON receipt_extractions(extracted_amount)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipt_extractions_extracted_date ON receipt_extractions(extracted_date)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipt_extractions_extracted_donor ON receipt_extractions(extracted_donor)")
        )
