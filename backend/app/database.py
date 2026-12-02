import os
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.orm import declarative_base, sessionmaker


BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATABASE_URL = f"sqlite:///{BACKEND_DIR / 'app.db'}"
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)


def _resolve_database_url(database_url: str) -> URL:
    resolved_url = make_url(database_url)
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
    """Apply additive SQLite changes while preserving existing receipt records."""
    Base.metadata.create_all(bind=target_engine)
    if target_engine.dialect.name != "sqlite":
        return
    inspector = inspect(target_engine)
    receipt_columns = {column["name"] for column in inspector.get_columns("receipts")}
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    with target_engine.begin() as connection:
        if "category_id" not in receipt_columns:
            connection.execute(
                text(
                    "ALTER TABLE receipts ADD COLUMN category_id INTEGER "
                    "REFERENCES categories(id) ON DELETE SET NULL"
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
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipts_category_id ON receipts(category_id)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipts_batch_id ON receipts(batch_id)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_receipt_batches_user_id ON receipt_batches(user_id)")
        )
