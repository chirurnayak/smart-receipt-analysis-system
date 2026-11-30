import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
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
